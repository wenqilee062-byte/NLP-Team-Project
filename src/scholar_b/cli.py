"""Command-line entry points for member B's evidence agent.

Subcommands: ``run`` consumes A's reading handoff and writes the formal
``evidence.json`` plus ``process_log.json``; ``export-schema`` writes the two
JSON Schemas; ``validate`` checks a produced evidence/process pair against the
handoff; ``report`` prints machine-readable coverage stats for member C.

No environment file or credential is loaded for ``handoff``, ``export-schema``,
``validate`` or ``report``. ``run`` needs network unless ``--offline`` is set.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tomllib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from .fulltext import PdfHttpClient
from .llm_agent import LLMAgent
from .llm_client import LLMClient, LLMConfig, LLMError
from .models import Evidence, Envelope, ProcessStep
from .orchestrator import Agent, AgentConfig
from scholar_a.consumer import ConsumerError, read_handoff


class CliError(ValueError):
    """An input or saved-contract error whose message contains no credentials."""


def _http_url(value: str) -> None:
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError
    except ValueError:
        raise CliError("proxy must be a valid HTTP(S) URL") from None


def _positive_int(value: Any, name: str, upper: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CliError(f"{name} must be a positive integer")
    if upper is not None and value > upper:
        raise CliError(f"{name} must be at most {upper}")
    return value


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        raise CliError("Unable to read a valid member_b.toml config") from None
    if not isinstance(config, dict):
        raise CliError("member_b.toml must be a table")
    for name in ("max_requests", "network_retries", "semantic_followup_rounds"):
        if name in config:
            _positive_int(config[name], name, 8 if name == "semantic_followup_rounds" else None)
    if "max_seconds" in config:
        if isinstance(config["max_seconds"], bool) or not isinstance(config["max_seconds"], (int, float)) \
                or not math.isfinite(config["max_seconds"]) or config["max_seconds"] <= 0:
            raise CliError("max_seconds must be finite and positive")
    if "proxy" in config and config.get("proxy"):
        _http_url(config["proxy"])
    return config


def _project_root(config_path: Path) -> Path:
    for directory in config_path.resolve().parents:
        if (directory / "pyproject.toml").is_file() or (directory / ".git").exists():
            return directory
    return config_path.resolve().parent


def export_schemas(output_dir: Path) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    models = {"evidence": Envelope[list[Evidence]], "process_log": Envelope[list[ProcessStep]]}
    paths: list[str] = []
    for name, model in models.items():
        path = output_dir / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths.append(str(path))
    return paths


def _load_evidence(path: Path) -> tuple[Any, Envelope[list[Evidence]]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        envelope = Envelope[list[Evidence]].model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise CliError(f"Cannot read valid JSON from {path.name}") from None
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        raise CliError(f"Invalid {path.name}: {first['msg']}") from None
    return raw, envelope


def _load_process_log(path: Path) -> Envelope[list[ProcessStep]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Envelope[list[ProcessStep]].model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise CliError(f"Cannot read valid JSON from {path.name}") from None
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        raise CliError(f"Invalid {path.name}: {first['msg']}") from None


def validate_artifacts(evidence_path: Path, process_path: Path, handoff: Path | None = None) -> dict[str, Any]:
    _, evidence = _load_evidence(evidence_path)
    process = _load_process_log(process_path)
    records = evidence.data
    ids = [record.evidence_id for record in records if record.evidence_id is not None]
    if len(ids) != len(set(ids)):
        raise CliError("evidence_id values must be unique within evidence.json")
    keys = [record.joint_key() for record in records]
    if len(keys) != len(set(keys)):
        raise CliError("evidence.json must not repeat a (paper_id, citing_id) relation")
    package = None
    denominator = {"relations": len(records), "unique_citing_ids": len({record.citing_id for record in records})}
    if handoff is not None:
        try:
            package = read_handoff(Path(handoff))
        except ConsumerError as error:
            raise CliError(str(error)) from None
        queue_keys = {(row.target_paper_id, row.citing_id) for row in package.reading_queue}
        for record in records:
            if record.joint_key() not in queue_keys:
                raise CliError(f"evidence relation outside the handoff queue: {record.joint_key()}")
            original = next(row for row in package.reading_queue
                            if (row.target_paper_id, row.citing_id) == record.joint_key())
            if record.source_paper_id != original.paper_id:
                raise CliError("evidence source_paper_id must retain A's original citing-paper id")
        denominator = {"relations": len(package.reading_queue),
                       "unique_citing_ids": len({row.citing_id for row in package.reading_queue})}
    counts: dict[str, int] = {}
    for record in records:
        status = record.check_status or "not_reviewed"
        counts[status] = counts.get(status, 0) + 1
    decisions = [step.action for step in process.data]
    stop_reasons = [step.stop_reason for step in process.data if step.stop_reason]
    return {
        "valid": True, "run_id": evidence.run_id,
        "evidence_count": len(records), "process_steps": len(process.data),
        "check_status_counts": counts,
        "verified": counts.get("verified", 0), "partial": counts.get("partial", 0),
        "include_in_main": sum(record.include_in_main is True for record in records),
        "unknown_with_reason": sum(record.labels is None and bool(record.unknown_reason) for record in records),
        "actions": sorted(set(decisions)), "stop_reasons": sorted(set(stop_reasons)),
        **denominator,
    }


def _report(evidence_path: Path, process_path: Path, handoff: Path | None) -> dict[str, Any]:
    info = validate_artifacts(evidence_path, process_path, handoff)
    return info


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scholar-b", description="Retrieve citing-paper full text and produce traced citation evidence.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="Consume A's handoff and emit evidence.json + process_log.json")
    run.add_argument("--handoff", type=Path, default=Path("handoff/20261206-member-b"), help="A's reading handoff directory")
    run.add_argument("--output", type=Path, required=True, help="New output directory (must not exist)")
    run.add_argument("--mode", choices=("pilot", "full"), default="pilot")
    run.add_argument("--config", type=Path, default=Path("configs/member_b.toml"))
    run.add_argument("--cache-dir", type=Path, default=None, help="PDF cache; defaults to <output-parent>/.cache/fulltext")
    run.add_argument("--offline", action="store_true", help="Serve cached PDFs only; misses are explicit failures")
    run.add_argument("--max-requests", type=int, help="Override the network-attempt budget")
    run.add_argument("--max-seconds", type=float, help="Override the elapsed-time budget")
    run.add_argument("--proxy", help="HTTP(S) proxy URL")
    run.add_argument("--engine", choices=("rules", "llm"), default="rules", help="Classification & decision engine")
    run.add_argument("--llm-model", default=None, help="Override LLM model id (e.g. deepseek-chat, qwen3.8-27b)")
    run.add_argument("--llm-cache-dir", type=Path, default=None, help="Disk cache for LLM replies")
    run.add_argument("--llm-offline", action="store_true", help="Serve cached LLM replies only")
    run.add_argument("--extra-url-map", type=Path, default=None, help="Optional JSON mapping citing_id -> extra open PDF URLs")
    run.add_argument("--secondary-cache-dir", type=Path, default=None, help="Optional local cache for secondary reference lookups")
    run.add_argument("--crop-screenshots", action="store_true", help="Optionally auto-crop local PNG screenshots around located PDF passages")

    schema = subparsers.add_parser("export-schema", help="Export the two formal JSON Schemas")
    schema.add_argument("--output", type=Path, default=Path("schemas"))

    validate = subparsers.add_parser("validate", help="Check evidence/process artifacts against the handoff")
    validate.add_argument("--evidence", type=Path, required=True)
    validate.add_argument("--process-log", type=Path, required=True)
    validate.add_argument("--handoff", type=Path, default=None)

    report = subparsers.add_parser("report", help="Print member-C coverage stats")
    report.add_argument("--evidence", type=Path, required=True)
    report.add_argument("--process-log", type=Path, required=True)
    report.add_argument("--handoff", type=Path, default=None)
    return parser


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def _run(args: argparse.Namespace) -> None:
    config = load_config(args.config)
    root = _project_root(args.config)
    handoff = Path(args.handoff)
    output = Path(args.output)
    if output.exists():
        raise CliError("Output directory already exists; choose a new directory")
    try:
        package = read_handoff(handoff)
    except ConsumerError as error:
        raise CliError(str(error)) from None
    max_requests = args.max_requests if args.max_requests is not None else config.get("max_requests", 80)
    max_seconds = args.max_seconds if args.max_seconds is not None else config.get("max_seconds", 600)
    retries = config.get("network_retries", 3)
    timeout = config.get("pdf_timeout_seconds", 60)
    proxy = args.proxy or config.get("proxy") or None
    cache_dir = args.cache_dir or root / ".cache" / "fulltext"
    agent_config = AgentConfig(
        max_requests=max_requests, max_seconds=max_seconds, retries=retries,
        proxy=proxy, offline=args.offline,
        semantic_followup_rounds=config.get("semantic_followup_rounds", 2), mode=args.mode,
    )
    engine = getattr(args, "engine", "rules")
    extra_urls: dict[str, list[str]] = {}
    if getattr(args, "extra_url_map", None):
        extra_urls = json.loads(Path(args.extra_url_map).read_text(encoding="utf-8"))

    followups = []
    report_sections: dict[str, Any] = {}
    screenshots_index: dict[str, Any] = {}
    screenshot_seconds = 0.0
    table_scans_triggered = 0
    crop_enabled = bool(getattr(args, "crop_screenshots", False))
    llm_stats: dict[str, Any] = {
        "provider": config.get("provider", ""),
        "model_id": config.get("model_id", ""),
        "llm_calls": 0,
        "llm_cache_hits": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "total_latency_seconds": 0.0,
    }
    llm_events: list[dict[str, Any]] = []

    with PdfHttpClient(cache_dir=cache_dir, max_requests=max_requests, max_seconds=max_seconds,
                       retries=retries, timeout=timeout, proxy=proxy, offline=args.offline) as client:
        if engine == "llm":
            llm_cfg = LLMConfig.from_env(
                project_root=root,
                model=getattr(args, "llm_model", None),
                offline=bool(getattr(args, "llm_offline", False)),
            )
            llm_cache = getattr(args, "llm_cache_dir", None) or (root / ".cache" / "llm")
            sec_cache = getattr(args, "secondary_cache_dir", None)
            shots_dir = (output / "screenshots") if crop_enabled else None
            with LLMClient(llm_cfg, llm_cache) as llm_client:
                llm_agent = LLMAgent(
                    package,
                    client,
                    llm_client,
                    agent_config,
                    extra_url_map=extra_urls,
                    secondary_cache_dir=sec_cache,
                    screenshots_dir=shots_dir,
                )
                evidence, process, summary, followups, report_sections = llm_agent.run(args.mode)
                llm_stats = llm_client.stats()
                llm_events = list(llm_client.events)
                screenshots_index = dict(llm_agent.screenshots)
                screenshot_seconds = round(llm_agent.screenshot_seconds, 3)
                table_scans_triggered = llm_agent.table_scans_triggered
        else:
            agent = Agent(package, client, agent_config)
            evidence, process, summary = agent.run(args.mode)
        request_events = list(client.events)
    run_id = package.run_id
    created_at = datetime.now(UTC)
    output.mkdir(parents=True, exist_ok=crop_enabled)
    _write(output / "evidence.json", Envelope[list[Evidence]](run_id=run_id, created_at=created_at, data=evidence))
    _write(output / "process_log.json", Envelope[list[ProcessStep]](run_id=run_id, created_at=created_at, data=process))
    summary_payload = {
        "schema_version": "0.1", "run_id": run_id, "created_at": created_at.isoformat().replace("+00:00", "Z"),
        "data": {**summary.as_dict(),
                 **llm_stats,
                 "engine": engine,
                 "secondary_followups": len(followups),
                 "table_scans_triggered": table_scans_triggered,
                 "screenshots_enabled": crop_enabled,
                 "screenshots_count": len(screenshots_index),
                 "screenshot_seconds": screenshot_seconds,
                 "parser": config.get("parser", "pymupdf"),
                 "semantic_followup_rounds": agent_config.semantic_followup_rounds,
                 "deterministic_only": engine != "llm",
                 "limitation": (
                     "LLM-driven citation analysis with autonomous multi-page reading, honor verification, and secondary reference followup."
                     if engine == "llm"
                     else "Deterministic-rule classification; not a human confirmation of citation intent."
                 )},
    }
    (output / "run_summary.json").write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "request_events.json").write_text(json.dumps(request_events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if engine == "llm":
        (output / "llm_events.json").write_text(json.dumps(llm_events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (output / "secondary_followups.json").write_text(
            json.dumps([f.as_dict() for f in followups], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if screenshots_index:
            (output / "screenshots_index.json").write_text(
                json.dumps(screenshots_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        (output / "llm_survey_summary.json").write_text(
            json.dumps(report_sections, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        md_lines = [f"# {package.scholar.name}四篇代表作学术影响力调研报告（LLM 智能体自动生成）", ""]
        if report_sections.get("overall_summary"):
            md_lines += ["## 总体发现", "", report_sections["overall_summary"], ""]
        for key in ("LGESQL", "StateNet", "Schema-Guided", "ShadowGNN"):
            if report_sections.get(key):
                md_lines += [f"## {key}", "", report_sections[key], ""]
        (output / "llm_survey_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    _print_json({"run_id": run_id, "output_dir": str(output.resolve()), **summary.as_dict(),
                 "process_steps": len(process), **llm_stats, "secondary_followups": len(followups)})


def _write(path: Path, envelope) -> None:
    path.write_text(envelope.model_dump_json(indent=2) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as error:
        return int(error.code)
    try:
        if args.command == "export-schema":
            _print_json({"schema_version": "0.1", "files": export_schemas(args.output)})
        elif args.command == "run":
            _run(args)
        elif args.command == "validate":
            _print_json(validate_artifacts(args.evidence, args.process_log, args.handoff))
        elif args.command == "report":
            _print_json(_report(args.evidence, args.process_log, args.handoff))
        return 0
    except CliError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, ValidationError, LLMError) as error:
        print(f"error: operation failed ({type(error).__name__}); inspect saved run records if present", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
