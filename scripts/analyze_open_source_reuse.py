"""Offline file comparisons and author-name intersections for the reuse pilot.

Checks the captured bytes first. Does not infer whole-project reuse percentages,
independent teams, personal identity, semantic adoption, or model performance.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from difflib import unified_diff
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unicodedata

from collect_open_source_reuse import ROOT, local, now, read, require, sha, verify


class AuthorsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.authors = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag.lower() == "meta" and attributes.get("name", "").lower() == "citation_author":
            self.authors.append(attributes.get("content", "").strip())


def normalize_name(name):
    parts = name.split(",", 1)
    name = " ".join(reversed(parts)) if len(parts) == 2 else name
    return " ".join(re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFKC", name).casefold()).split())


def analyze(root):
    captured = io.StringIO()
    with redirect_stdout(captured):
        require(verify(SimpleNamespace(output=root)) == 0, "Source verification failed")
    requests = read(root / "requests.json")
    repositories = {row["key"]: row for row in read(root / "repositories.json")}

    def source(key, kind="source", path=None):
        matches = [r for r in requests if r["key"] == key and r["kind"] == kind
                   and r["outcome"] == "success" and r["path"]
                   and (path is None or r.get("repository_path") == path)]
        if len(matches) != 1:
            return None
        entry = matches[0]
        if kind == "repo_file":
            row = repositories[key]
            require(entry["revision"] == row["head_sha"] and any(
                f["repository_path"] == path and f["request_id"] == entry["request_id"]
                and f["status"] == "saved" for f in row["files"]), "File index mismatch")
        return entry

    def describe(entry):
        body = local(root, entry["path"]).read_bytes()
        text = body.decode("utf-8")
        return {"request_id": entry["request_id"], "source_url": entry["original_url"],
                "snapshot": entry["path"], "revision": entry.get("revision"),
                "bytes": len(body), "sha256": sha(body), "line_count": len(text.splitlines())}, body, text

    comparisons = []
    for downstream, prefix in (("metasql", "nl2sql_models/lgesql/"), ("s2sql", "s2sql/")):
        for path in ("model/encoder/lgesql.py", "model/model_constructor.py"):
            left, right = source("lgesql", "repo_file", path), source(downstream, "repo_file", prefix + path)
            result = {"upstream": "lgesql", "downstream": downstream,
                      "upstream_path": path, "downstream_path": prefix + path}
            if left is None or right is None:
                result.update(status="unknown", reason="required_successful_snapshot_missing_or_ambiguous")
            else:
                linfo, lbytes, ltext = describe(left)
                rinfo, rbytes, rtext = describe(right)
                lf = lambda text: text.replace("\r\n", "\n").replace("\r", "\n")
                result.update(status="compared", left=linfo, right=rinfo,
                    byte_equal=lbytes == rbytes, text_equal_lf=lf(ltext) == lf(rtext),
                    unified_diff="\n".join(unified_diff(ltext.splitlines(), rtext.splitlines(),
                        fromfile=left["original_url"], tofile=right["original_url"], lineterm="")))
            comparisons.append(result)

    author_records = {}
    for key in ("lgesql-paper", "s2sql-paper", "metasql-paper"):
        entry = source(key)
        row = {"status": "unknown", "authors": None, "normalized_names": None}
        if entry:
            body = local(root, entry["path"]).read_bytes()
            row.update(source_url=entry["original_url"], request_id=entry["request_id"],
                       snapshot=entry["path"], sha256=sha(body))
            if key == "metasql-paper":
                authors = json.loads(body).get("message", {}).get("author", [])
                names = [" ".join(filter(None, (a.get("given"), a.get("family")))) for a in authors]
                complete = bool(authors) and all(a.get("given") and a.get("family") for a in authors)
            else:
                parser = AuthorsParser()
                parser.feed(body.decode("utf-8"))
                names = parser.authors
                complete = bool(names) and all(names)
            row.update(authors=names, normalized_names=[normalize_name(n) for n in names],
                       status="available" if complete else "unknown")
        author_records[key] = row
    intersections = []
    for downstream in ("s2sql-paper", "metasql-paper"):
        left, right = author_records["lgesql-paper"], author_records[downstream]
        available = left["status"] == right["status"] == "available"
        intersections.append({"upstream": "lgesql-paper", "downstream": downstream,
            "status": "compared_names" if available else "unknown",
            "normalized_name_intersection": sorted(set(left["normalized_names"]) & set(right["normalized_names"])) if available else None})
    return {"schema_version": "1.0", "generated_at": now(),
        "input_integrity": json.loads(captured.getvalue()),
        "input_manifest_sha256": {name: sha((root / name).read_bytes()) for name in
                                  ("config.json", "requests.json", "repositories.json", "summary.json")},
        "file_comparisons": comparisons, "author_records": author_records,
        "author_name_intersections": intersections, "network_requests": 0,
        "limitations": ["Only the listed files are compared; no project-wide reuse percentage.",
            "LF normalization changes line endings only; unified diff is line-oriented.",
            "Author-name overlap is not identity verification or proof of team independence.",
            "Missing author data produces unknown, not an empty overlap.",
            "No automated semantic reuse or performance judgments are made."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    require(output.is_relative_to(ROOT) and not any(p.startswith(".") for p in output.relative_to(ROOT).parts),
            "Output must be a public repository path")
    require(not output.exists(), "Output exists; choose a new file")
    result = analyze(Path(args.input).resolve())
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "saved", "output": str(output),
                      "file_pairs": len(result["file_comparisons"]), "network_requests": 0}))


if __name__ == "__main__":
    main()
