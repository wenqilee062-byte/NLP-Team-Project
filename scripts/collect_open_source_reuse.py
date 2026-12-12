"""Capture bounded public source snapshots; verify saved bytes without network.

No API keys, environment files, model calls, automatic retries, or reuse judgments.
Usage: python scripts/collect_open_source_reuse.py collect --config config.json
       --output data/new-run [--proxy http://127.0.0.1:7890]
       python scripts/collect_open_source_reuse.py verify --output data/new-run
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
HOSTS = {"api.github.com", "raw.githubusercontent.com", "github.com", "api.crossref.org",
         "aclanthology.org", "arxiv.org", "export.arxiv.org"}
HEADERS = {"date", "etag", "content-type", "last-modified", "x-ratelimit-limit",
           "x-ratelimit-remaining", "x-ratelimit-reset", "location"}
MAX_BYTES = 15 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.now(UTC).isoformat()


def sha(body):
    return hashlib.sha256(body).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def public_url(url):
    parts = urlsplit(url)
    allowed_query = not parts.query or (parts.hostname == "api.github.com"
        and re.fullmatch(r"/repos/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+/git/trees/[0-9a-f]{40}", parts.path)
        and parts.query == "recursive=1")
    require(parts.scheme == "https" and parts.hostname in HOSTS
            and parts.port in (None, 443) and not parts.username
            and not parts.password and allowed_query and not parts.fragment,
            "Only credential-free HTTPS URLs on documented public hosts are allowed")
    return url


def local(root, relative):
    require(isinstance(relative, str) and "\\" not in relative
            and not PurePosixPath(relative).is_absolute()
            and all(p not in ("", ".", "..") and ":" not in p
                    for p in relative.split("/")), "Unsafe relative path")
    result = (root / relative).resolve()
    require(result.is_relative_to(root.resolve()), "Path escapes output directory")
    return result


def validate_config(config):
    require(isinstance(config, dict), "Configuration must be an object")
    require(type(config.get("max_requests", 60)) is int
            and 1 <= config.get("max_requests", 60) <= 200, "Invalid request budget")
    require(isinstance(config.get("timeout_seconds", 25), (int, float))
            and 0 < config.get("timeout_seconds", 25) <= 30, "Invalid timeout")
    keys, paths = set(), set()
    for group in ("repos", "sources"):
        require(isinstance(config.get(group, []), list), "Source groups must be lists")
        for item in config.get(group, []):
            key = item["key"]
            require(re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", key) and key not in keys,
                    "Source keys must be unique safe lowercase names")
            keys.add(key)
            if group == "repos":
                require(re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", item["repository"])
                        and item["repository"].split("/")[1] not in (".", ".."),
                        "Invalid repository identifier")
                require(isinstance(item.get("files", []), list), "Files must be a list")
                for path in item.get("files", []):
                    local(ROOT, path)
                names = [f"{key}--metadata.json", f"{key}--head.json"]
                names += [f"{key}--file-{i:02d}.txt"
                          for i in range(1, len(item.get("files", [])) + 1)]
            else:
                public_url(item["url"])
                require(re.fullmatch(r"[a-z0-9]{1,8}", item.get("suffix", "txt")),
                        "Invalid snapshot suffix")
                names = [f"{key}.{item.get('suffix', 'txt')}"]
            require(not paths.intersection(names), "Snapshot filenames collide")
            paths.update(names)
    require(keys, "At least one repository or source is required")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Collector:
    def __init__(self, output, config, proxy):
        self.output, self.config = output, config
        # Explicit proxy configuration avoids reading ambient credentials or .env.
        proxies = {}
        if proxy:
            parsed = urlsplit(proxy)
            require(parsed.scheme in ("http", "https") and parsed.hostname
                    and not parsed.username and not parsed.password
                    and not parsed.query and not parsed.fragment,
                    "Proxy must not contain credentials or query parameters")
            proxies = {"http": proxy, "https": proxy}
        self.opener = build_opener(ProxyHandler(proxies), NoRedirect())
        self.requests, self.skipped, self.issues = [], [], []

    def get(self, url, filename, context):
        original = public_url(url)
        for hop in range(6):
            if len(self.requests) >= self.config.get("max_requests", 60):
                self.skipped.append({"url": url, "reason": "request_budget", **context})
                return None
            public_url(url)
            index = len(self.requests) + 1
            relative = f"snapshots/{filename}" if hop == 0 else f"snapshots/redirect-{index:03d}.bin"
            entry = {"request_id": index, "url": url, "original_url": original,
                     "started_at": now(), "http_status": None, "headers": {},
                     "path": None, "bytes": None, "sha256": None, **context}
            started = time.monotonic()
            body = None
            try:
                request = Request(url, headers={"User-Agent": "scholar-reuse-pilot/1.0",
                                               "Accept": "*/*"})
                try:
                    response = self.opener.open(request, timeout=self.config.get("timeout_seconds", 25))
                except HTTPError as error:
                    response = error
                with response:
                    entry["http_status"] = response.code
                    entry["headers"] = {k.lower(): v for k, v in response.headers.items()
                                         if k.lower() in HEADERS}
                    body = response.read(MAX_BYTES + 1)
                require(len(body) <= MAX_BYTES, "Response exceeds snapshot size limit")
                local(self.output, relative).write_bytes(body)
                entry.update(path=relative, bytes=len(body), sha256=sha(body))
                entry["outcome"] = "success" if 200 <= entry["http_status"] < 300 else "http_error"
            except (URLError, OSError, TimeoutError, ValueError) as error:
                entry["outcome"] = "error"
                # Exception class only: transport messages can include local details.
                entry["error_type"] = type(error).__name__
            entry.update(finished_at=now(), elapsed_seconds=round(time.monotonic() - started, 6))
            self.requests.append(entry)
            save(self.output / "requests.json", self.requests)
            if entry["http_status"] in (301, 302, 303, 307, 308) and "location" in entry["headers"]:
                entry["outcome"] = "redirect"
                save(self.output / "requests.json", self.requests)
                url = urljoin(url, entry["headers"]["location"])
                try:
                    public_url(url)
                except ValueError:
                    self.issues.append({"key": context["key"], "reason": "redirect_not_allowed"})
                    return None
                continue
            return entry if entry["outcome"] == "success" else None
        self.issues.append({"key": context["key"], "reason": "redirect_limit"})
        return None

    def json_request(self, url, filename, context):
        entry = self.get(url, filename, context)
        if not entry:
            return None, None
        try:
            return read(local(self.output, entry["path"])), entry["request_id"]
        except (ValueError, UnicodeError):
            self.issues.append({"key": context["key"], "reason": "invalid_json"})
            return None, entry["request_id"]


def collect(args):
    config = read(Path(args.config))
    validate_config(config)
    output = Path(args.output).resolve()
    require(output.is_relative_to(ROOT) and output != ROOT
            and not any(part.startswith(".") for part in output.relative_to(ROOT).parts),
            "Output must be a new public directory under the repository")
    require(not output.exists(), "Output exists; use a new directory")
    collector = Collector(output, config, args.proxy)
    output.mkdir(parents=True, exist_ok=False)
    (output / "snapshots").mkdir()
    save(output / "config.json", config)
    started = now()
    repos = []
    for item in config.get("repos", []):
        key, repo = item["key"], item["repository"]
        row = {"key": key, "repository": repo, "head_sha": None, "files": []}
        repos.append(row)
        metadata, request_id = collector.json_request(f"https://api.github.com/repos/{repo}",
                    f"{key}--metadata.json", {"key": key, "kind": "repo_metadata"})
        row["metadata_request_id"] = request_id
        if not isinstance(metadata, dict) or not metadata.get("default_branch"):
            collector.issues.append({"key": key, "reason": "metadata_unavailable"})
            continue
        row["metrics"] = {field: metadata.get(field) for field in (
            "full_name", "html_url", "default_branch", "stargazers_count", "forks_count",
            "subscribers_count", "open_issues_count", "archived", "fork", "created_at", "pushed_at")}
        row["license_spdx"] = (metadata.get("license") or {}).get("spdx_id")
        head, request_id = collector.json_request(
            f"https://api.github.com/repos/{repo}/commits/{quote(metadata['default_branch'], safe='')}",
            f"{key}--head.json", {"key": key, "kind": "repo_head"})
        row["head_request_id"] = request_id
        revision = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            collector.issues.append({"key": key, "reason": "head_unavailable"})
            continue
        row["head_sha"] = revision
        for i, path in enumerate(item.get("files", []), 1):
            url = f"https://raw.githubusercontent.com/{repo}/{revision}/{quote(path, safe='/')}"
            entry = collector.get(url, f"{key}--file-{i:02d}.txt",
                {"key": key, "kind": "repo_file", "repository_path": path, "revision": revision})
            row["files"].append({"repository_path": path, "url": url,
                "request_id": entry["request_id"] if entry else None,
                "status": "saved" if entry else "unavailable"})
    for item in config.get("sources", []):
        collector.get(item["url"], f"{item['key']}.{item.get('suffix', 'txt')}",
                      {"key": item["key"], "kind": "source"})
    save(output / "requests.json", collector.requests)
    save(output / "repositories.json", repos)
    counts = Counter(r["outcome"] for r in collector.requests)
    summary = {"schema_version": "1.0", "started_at": started, "finished_at": now(),
        "actual_http_attempts": len(collector.requests), "max_requests": config.get("max_requests", 60),
        "outcomes": dict(counts), "skipped": collector.skipped, "issues": collector.issues,
        "snapshots": sum(r["path"] is not None for r in collector.requests),
        "status": "partial" if counts["error"] or counts["http_error"] or collector.skipped or collector.issues else "complete",
        "scope": "Public snapshots only; no semantic reuse judgment, no model execution or keys."}
    save(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "complete" else 2


def verify(args):
    output = Path(args.output).resolve()
    config, requests = read(output / "config.json"), read(output / "requests.json")
    validate_config(config)
    repos, summary = read(output / "repositories.json"), read(output / "summary.json")
    by_key = {r["key"]: r for r in repos}
    source_by_key = {s["key"]: s for s in config.get("sources", [])}
    repo_config = {r["key"]: r for r in config.get("repos", [])}
    expected, verified = set(), 0
    require(len(requests) == summary["actual_http_attempts"] <= config.get("max_requests", 60),
            "Request count differs from summary or budget")
    require(len(by_key) == len(repos) == len(repo_config) and by_key.keys() == repo_config.keys(),
            "Repository index differs from configuration")
    for i, entry in enumerate(requests, 1):
        require(entry["request_id"] == i, "Request IDs are not contiguous")
        public_url(entry["url"])
        original, key = entry["original_url"], entry["key"]
        if entry["kind"] == "source":
            require(key in source_by_key and original == source_by_key[key]["url"], "Source URL mismatch")
        else:
            require(key in repo_config, "Unknown repository key")
            repo, row = repo_config[key]["repository"], by_key[key]
            require(row["repository"] == repo, "Repository identity mismatch")
            if entry["kind"] == "repo_metadata":
                require(original == f"https://api.github.com/repos/{repo}", "Metadata URL mismatch")
            elif entry["kind"] == "repo_head":
                require(original == f"https://api.github.com/repos/{repo}/commits/{quote(row['metrics']['default_branch'], safe='')}",
                        "Head URL mismatch")
            elif entry["kind"] == "repo_file":
                revision, path = row["head_sha"], entry["repository_path"]
                require(re.fullmatch(r"[0-9a-f]{40}", revision or "")
                        and revision == entry["revision"] and path in repo_config[key].get("files", []),
                        "File is not pinned to the captured commit")
                require(original == f"https://raw.githubusercontent.com/{repo}/{revision}/{quote(path, safe='/')}",
                        "Raw file URL mismatch")
            else:
                raise ValueError("Unknown request kind")
        if entry["path"] is not None:
            require(entry["path"].startswith("snapshots/") and entry["path"] not in expected,
                    "Snapshot paths must be distinct and inside snapshots")
            body = local(output, entry["path"]).read_bytes()
            require(len(body) == entry["bytes"] and sha(body) == entry["sha256"], "Snapshot integrity mismatch")
            expected.add(entry["path"])
            verified += 1
    for row in repos:
        if row["head_sha"]:
            request = requests[row["head_request_id"] - 1]
            require(read(local(output, request["path"]))["sha"] == row["head_sha"], "Saved head SHA mismatch")
    actual = {p.relative_to(output).as_posix() for p in (output / "snapshots").rglob("*") if p.is_file()}
    require(actual == expected and verified == summary["snapshots"], "Snapshot inventory mismatch")
    require(dict(Counter(r["outcome"] for r in requests)) == summary["outcomes"], "Outcome counts mismatch")
    result = {"status": "verified", "snapshots_verified": verified,
              "actual_http_attempts": len(requests), "collection_status": summary["status"],
              "network_requests_during_verification": 0,
              "limitation": "Integrity and fixed source references checked; semantic claims are not validated."}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("collect")
    command.add_argument("--config", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--proxy")
    command = commands.add_parser("verify")
    command.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        return collect(args) if args.command == "collect" else verify(args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({"status": "error", "error_type": type(error).__name__,
                          "message": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
