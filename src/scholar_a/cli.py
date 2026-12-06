"""Command-line entry points for bounded runs and file-contract validation."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tomllib
from collections.abc import MutableMapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from .http import JsonHttpClient, SourceError
from .models import CitingPaper, Envelope, Paper, Scholar
from .pipeline import Pipeline
from .refine import refine_run
from .handoff import export_handoff


class CliError(ValueError):
    """An input or saved-contract error whose message contains no credentials."""


CORE_SCHEMAS = {
    "scholar": Envelope[Scholar],
    "representative_papers": Envelope[list[Paper]],
    "citing_papers": Envelope[dict[str, list[CitingPaper]]],
    "manifest": Envelope[dict[str, Any]],
}


def load_env_file(path: Path, environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Read literal NAME=value assignments; existing process values win.

    Supports blank lines, comments, optional ``export`` and outer quotes.
    It never evaluates shell syntax or expands environment variables. Invalid
    lines are rejected before any values are applied; diagnostics omit values.
    """
    destination = os.environ if environ is None else environ
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise CliError("Unable to read the project .env file") from None
    parsed: dict[str, str] = {}
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise CliError(f".env line {number}: expected NAME=value")
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise CliError(f".env line {number}: invalid variable name")
        if value.startswith(("'", '"')):
            closing = value.find(value[0], 1)
            trailing = value[closing + 1:].strip() if closing >= 0 else ""
            if closing < 0 or (trailing and not trailing.startswith("#")):
                raise CliError(f".env line {number}: unmatched quotes or trailing content")
            value = value[1:closing]
        elif value.startswith("#"):
            value = ""
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if "\x00" in value:
            raise CliError(f".env line {number}: invalid null character")
        parsed[name] = value
    loaded = []
    for name, value in parsed.items():
        if name not in destination:
            destination[name] = value
            loaded.append(name)
    return loaded


def _positive_integer(value: Any, name: str, upper: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CliError(f"{name} must be a positive integer")
    if upper is not None and value > upper:
        raise CliError(f"{name} must be at most {upper}")
    return value


def load_config(path: Path, *, max_requests: int | None = None, max_seconds: float | None = None) -> dict:
    """Load TOML and validate effective bounds before making network requests."""
    try:
        with path.open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        raise CliError("Unable to read a valid TOML config file") from None
    for name in ("name", "institution", "homepage", "scholar_id"):
        if not isinstance(config.get(name), str) or not config[name].strip():
            raise CliError(f"Config field {name} must be a non-empty string")
        config[name] = config[name].strip()
    _http_url(config["homepage"], "homepage")
    cutoff = config.get("cutoff_date")
    if not isinstance(cutoff, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cutoff):
        raise CliError("cutoff_date must be a quoted YYYY-MM-DD date")
    try:
        date.fromisoformat(cutoff)
    except ValueError:
        raise CliError("cutoff_date is not a valid calendar date") from None
    if max_requests is not None:
        config["max_requests"] = max_requests
    if max_seconds is not None:
        config["max_seconds"] = max_seconds
    for name, upper in (("representative_limit", 4), ("candidate_limit", 20), ("deep_read_limit", 10),
                        ("max_requests", None), ("max_author_pages", None)):
        _positive_integer(config.get(name), name, upper)
    if config["deep_read_limit"] > config["candidate_limit"]:
        raise CliError("deep_read_limit cannot exceed candidate_limit")
    if "discovery_limit" in config:
        _positive_integer(config["discovery_limit"], "discovery_limit", 500)
        if config["discovery_limit"] < config["candidate_limit"]:
            raise CliError("discovery_limit cannot be smaller than candidate_limit")
        _positive_integer(config.setdefault("source_page_size", 100), "source_page_size", 100)
        _positive_integer(config.setdefault("discovery_max_pages", 5), "discovery_max_pages", 10)
    if config.get("run_role", "delivery") not in {"delivery", "experiment"}:
        raise CliError("run_role must be delivery or experiment")
    total_limit = _positive_integer(config.setdefault("total_deep_read_limit", 30), "total_deep_read_limit", 30)
    deep_limits = config.get("deep_read_limits", {})
    if not isinstance(deep_limits, dict):
        raise CliError("deep_read_limits must be a DOI-to-limit table")
    normalised_limits = {}
    for doi, limit in deep_limits.items():
        if not isinstance(doi, str) or not re.fullmatch(r"10\.\d{4,9}/\S+", doi, re.I):
            raise CliError("deep_read_limits keys must be DOI identifiers")
        normalised_doi = doi.casefold()
        if normalised_doi in normalised_limits:
            raise CliError("deep_read_limits DOI keys must be unique ignoring case")
        normalised_limits[normalised_doi] = _positive_integer(limit, "deep_read_limits value", min(10, config["candidate_limit"]))
    if len(normalised_limits) > config["representative_limit"]:
        raise CliError("deep_read_limits cannot allocate more papers than representative_limit")
    allocated = sum(normalised_limits.values()) + (config["representative_limit"] - len(normalised_limits)) * config["deep_read_limit"]
    if allocated > total_limit:
        raise CliError("Per-paper deep-read allocations, including default limits, exceed total_deep_read_limit")
    config["deep_read_limits"] = normalised_limits
    representative_dois = config.get("representative_dois")
    if representative_dois is not None:
        if not isinstance(representative_dois, list) or len(representative_dois) != config["representative_limit"]:
            raise CliError("representative_dois must contain exactly representative_limit DOI identifiers")
        if any(not isinstance(doi, str) or not re.fullmatch(r"10\.\d{4,9}/\S+", doi, re.I) for doi in representative_dois):
            raise CliError("representative_dois must contain DOI identifiers without URL prefixes")
        representative_dois = [doi.casefold() for doi in representative_dois]
        if len(set(representative_dois)) != len(representative_dois):
            raise CliError("representative_dois must be unique ignoring case")
        if not set(normalised_limits).issubset(representative_dois):
            raise CliError("deep_read_limits contains a DOI outside representative_dois")
        config["representative_dois"] = representative_dois
    seconds = config.get("max_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
        raise CliError("max_seconds must be finite and positive")
    retries = config.setdefault("network_retries", 3)
    if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 3:
        raise CliError("network_retries must be an integer between 0 and 3")
    anchors = config.get("anchors")
    if not isinstance(anchors, list) or not anchors:
        raise CliError("anchors must be a non-empty list of publisher-verified papers")
    dois = set()
    for index, anchor in enumerate(anchors, 1):
        if not isinstance(anchor, dict):
            raise CliError(f"Anchor {index} must be a table")
        for name in ("doi", "title", "url", "contribution"):
            if not isinstance(anchor.get(name), str) or not anchor[name].strip():
                raise CliError(f"Anchor {index} field {name} must be a non-empty string")
            anchor[name] = anchor[name].strip()
        if not re.fullmatch(r"10\.\d{4,9}/\S+", anchor["doi"], re.I):
            raise CliError(f"Anchor {index} must use a DOI identifier, without a URL prefix")
        if anchor["doi"].casefold() in dois:
            raise CliError("Anchor DOIs must be unique")
        dois.add(anchor["doi"].casefold())
        _http_url(anchor["url"], f"Anchor {index} url")
        aliases = anchor.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(value, str) or not value.strip() for value in aliases):
            raise CliError(f"Anchor {index} aliases must be non-empty strings")
    orcid = config.get("verified_orcid")
    if orcid is not None and (not isinstance(orcid, str) or not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid)):
        raise CliError("verified_orcid must be a hyphenated ORCID identifier")
    return config


def _http_url(value: str, name: str) -> None:
    try:
        parts = urlsplit(value)
        valid = parts.scheme in {"http", "https"} and bool(parts.hostname)
        _ = parts.port
    except ValueError:
        valid = False
    if not valid:
        raise CliError(f"{name} must be a valid HTTP(S) URL")


def _project_root(config_path: Path) -> Path:
    for directory in config_path.resolve().parents:
        if (directory / "pyproject.toml").is_file() or (directory / ".git").exists():
            return directory
    return config_path.resolve().parent.parent if config_path.parent.name == "configs" else config_path.resolve().parent


def export_schemas(output_dir: Path) -> list[str]:
    """Write the four versioned envelope JSON Schemas."""
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, model in CORE_SCHEMAS.items():
        path = output_dir / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths.append(str(path))
    return paths


def validate_run(run_dir: Path, *, config: dict | None = None) -> dict[str, Any]:
    """Validate saved envelopes, cross-file IDs, flags and declared counts."""
    parsed = {}
    for name, model in CORE_SCHEMAS.items():
        try:
            parsed[name] = model.model_validate_json((run_dir / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            raise CliError(f"Cannot read required output {name}.json") from None
        except ValidationError:
            raise CliError(f"Invalid schema or values in {name}.json") from None
    run_ids = {value.run_id for value in parsed.values()}
    if len(run_ids) != 1:
        raise CliError("Core output run_id values do not match")
    representatives = parsed["representative_papers"].data
    ids = [paper.paper_id for paper in representatives]
    if len(ids) != len(set(ids)):
        raise CliError("Representative paper_id values must be unique")
    if len(ids) > 4:
        raise CliError("At most 4 representative papers are allowed")
    citing = parsed["citing_papers"].data
    if set(citing) != set(ids):
        raise CliError("Citation groups must match the representative paper_id values, including empty groups")
    manifest = parsed["manifest"].data
    mode = manifest.get("mode")
    total_limit = _positive_integer(manifest.get("total_deep_read_limit", 30), "Manifest total_deep_read_limit", 30)
    candidate_limit = _positive_integer(manifest.get("candidate_limit", 20), "Manifest candidate_limit", 20)
    per_target_limits = manifest.get("per_target_deep_read_limits")
    if per_target_limits is not None:
        if not isinstance(per_target_limits, dict) or set(per_target_limits) != set(ids):
            raise CliError("Manifest per_target_deep_read_limits must cover exactly the saved representative IDs")
        for limit in per_target_limits.values():
            _positive_integer(limit, "Manifest per-target deep-read limit", 10)
        if sum(per_target_limits.values()) > total_limit:
            raise CliError("Manifest per-target allocations exceed the total deep-read limit")
    if config is not None:
        total_limit = min(total_limit, config.get("total_deep_read_limit", 30))
        candidate_limit = min(candidate_limit, config["candidate_limit"])
        if len(ids) > config["representative_limit"]:
            raise CliError("Representative count exceeds the requested configuration")
    if mode == "pilot":
        total_limit = min(total_limit, 5)
    representative_by_id = {paper.paper_id: paper for paper in representatives}
    candidates = deep_reads = 0
    for target_id, papers in citing.items():
        seen = set()
        group_candidates = group_deep = 0
        for paper in papers:
            if paper.target_paper_id != target_id:
                raise CliError("A citation target_paper_id does not match its group")
            if paper.citing_id in seen:
                raise CliError("Duplicate citing_id within a target group")
            seen.add(paper.citing_id)
            if paper.selected_for_deep_read and (not paper.candidate_selected or paper.relation_status != "database_confirmed"):
                raise CliError("Deep-read records require candidate selection and a database-confirmed citation relation")
            group_candidates += paper.candidate_selected
            group_deep += paper.selected_for_deep_read
        deep_limit = per_target_limits[target_id] if per_target_limits is not None else 10
        if config is not None:
            doi = representative_by_id[target_id].external_ids.get("doi", "").casefold()
            requested = config.get("deep_read_limits", {}).get(doi, config["deep_read_limit"])
            deep_limit = min(deep_limit, requested)
        if mode == "pilot":
            deep_limit = min(deep_limit, 5)
        if group_candidates > candidate_limit or group_deep > deep_limit:
            raise CliError("Per-target candidate/deep-read selections exceed their configured limits")
        candidates += group_candidates
        deep_reads += group_deep
    if deep_reads > total_limit:
        raise CliError("Selected deep-read records exceed the total budget")
    counts = {"representatives": len(ids), "candidate_selected": candidates, "selected_for_deep_read": deep_reads}
    for name, expected in counts.items():
        if name in manifest and (type(manifest[name]) is not int or manifest[name] != expected):
            raise CliError(f"Manifest count {name} does not match the saved records")
    if "identity_status" in manifest and manifest["identity_status"] != parsed["scholar"].data.identity_status:
        raise CliError("Manifest identity_status does not match scholar.json")
    return {"valid": True, "run_id": next(iter(run_ids)), **counts,
            "run_role": manifest.get("run_role", "delivery"),
            "status": manifest.get("status", "unspecified")}


def _sensitive_name(name: str) -> bool:
    normal = re.sub(r"[^a-z0-9]", "", name.casefold())
    return normal in {"key", "token", "password", "secret", "authorization", "cookie"} or normal.endswith(("apikey", "accesstoken", "refreshtoken", "password", "secret"))


def _safe_output(value: Any) -> Any:
    secrets = [text for name, text in os.environ.items() if _sensitive_name(name) and len(text) >= 4]

    def clean(item: Any) -> Any:
        if isinstance(item, dict):
            return {key: "[REDACTED]" if _sensitive_name(str(key)) else clean(val) for key, val in item.items()}
        if isinstance(item, list):
            return [clean(val) for val in item]
        if isinstance(item, str):
            for secret in sorted(secrets, key=len, reverse=True):
                item = item.replace(secret, "[REDACTED]")
        return item
    return clean(value)


def _print_json(value: Any) -> None:
    print(json.dumps(_safe_output(value), ensure_ascii=False, indent=2, allow_nan=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scholar-a", description="Retrieve bounded, traceable scholar metadata and incoming citations.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run = subparsers.add_parser("run", help="Run the pilot or full metadata workflow")
    run.add_argument("--config", type=Path, default=Path("configs/chen_lu.toml"), help="TOML config (default: configs/chen_lu.toml)")
    run.add_argument("--mode", choices=("pilot", "full"), default="pilot")
    run.add_argument("--strategy", choices=("baseline", "multisource", "enhanced"), default="enhanced",
                     help="OpenAlex baseline; add S2 with multisource; additionally search aliases with enhanced")
    run.add_argument("--output", type=Path, help="New run directory; defaults to project runs/<UTC timestamp>-<mode>-<strategy>")
    run.add_argument("--cache-dir", type=Path, help="HTTP cache; defaults to project .cache/http")
    run.add_argument("--proxy", help="HTTP(S) proxy URL; falls back to SCHOLAR_HTTP_PROXY, then the standard process proxy environment")
    run.add_argument("--offline", action="store_true", help="Use cached responses only; cache misses remain explicit failures")
    run.add_argument("--max-requests", type=int, help="Override the positive network-attempt budget")
    run.add_argument("--max-seconds", type=float, help="Override the positive elapsed-time budget")
    schema = subparsers.add_parser("export-schema", help="Export the four core envelope JSON Schemas")
    schema.add_argument("--output", type=Path, default=Path("schemas"))
    validate = subparsers.add_parser("validate", help="Check saved schemas, IDs, selection flags and coverage counts")
    validate.add_argument("run_dir", type=Path)
    refine = subparsers.add_parser("refine", help="Fill a frozen delivery queue's metadata gaps without changing its IDs or allocations")
    refine.add_argument("--source", type=Path, required=True)
    refine.add_argument("--output", type=Path, required=True)
    refine.add_argument("--config", type=Path, default=Path("configs/chen_lu.toml"))
    refine.add_argument("--chronology", type=Path, help="Explicitly sourced, version-specific date reviews")
    refine.add_argument("--cache-dir", type=Path)
    refine.add_argument("--proxy")
    refine.add_argument("--offline", action="store_true")
    refine.add_argument("--max-requests", type=int)
    refine.add_argument("--max-seconds", type=float)
    handoff = subparsers.add_parser("handoff", help="Export the single 30-relation queue and a five-relation pilot for B")
    handoff.add_argument("--source", type=Path, required=True)
    handoff.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for valid outputs (including explicit partial runs), 2 for inputs."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as error:
        return int(error.code)
    try:
        if args.command == "export-schema":
            _print_json({"schema_version": "0.1", "files": export_schemas(args.output)})
        elif args.command == "validate":
            _print_json(validate_run(args.run_dir))
        elif args.command == "handoff":
            manifest = validate_run(args.source)
            if manifest.get("run_role") == "experiment":
                raise CliError("An experiment cannot create an additional reading allocation")
            _print_json(export_handoff(args.source, args.output))
        else:
            config = load_config(args.config, max_requests=args.max_requests, max_seconds=args.max_seconds)
            root = _project_root(args.config)
            load_env_file(root / ".env")
            proxy = args.proxy or os.environ.get("SCHOLAR_HTTP_PROXY") or None
            if proxy is not None:
                _http_url(proxy, "proxy")
            output = args.output or root / "runs" / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{args.mode}-{args.strategy}"
            if output.exists():
                raise CliError("Output directory already exists; choose a new run directory")
            cache = args.cache_dir or root / ".cache" / "http"
            with JsonHttpClient(cache_dir=cache, max_requests=config["max_requests"], max_seconds=config["max_seconds"],
                                retries=config["network_retries"], proxy=proxy, offline=args.offline) as client:
                if args.command == "refine":
                    validate_run(args.source)
                    manifest = refine_run(args.source, output, config, client, args.chronology)
                else:
                    manifest = Pipeline(config, client, output, mode=args.mode, strategy=args.strategy).run()
            validate_run(output, config=config)
            _print_json({**manifest, "output_dir": str(output.resolve())})
        return 0
    except CliError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, SourceError) as error:
        # Third-party exceptions can embed a URL or credentials. Report type only.
        print(f"error: operation failed ({type(error).__name__}); inspect the saved run records if present", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
