"""Compare three saved metadata runs without performing retrieval.

Example (from the repository root, using the project environment)::

    python scripts/compare_runs.py --baseline runs/base --multisource runs/multi \
        --enhanced runs/enhanced --output runs/comparison.json

The input paths are run directories containing manifest.json, coverage.json and
citing_papers.json envelopes.  No precision, recall, positive-impact or team-
independence claims are inferred from these database-metadata counts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Support running this source-tree utility before an editable package install.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.models import CitingPaper, Envelope, Paper  # noqa: E402
from scholar_a.ranking import deduplicate_papers  # noqa: E402


METRIC_DEFINITIONS = {
    "raw": "coverage.raw_records: normalized pre-deduplication pool records, not all raw API hits; null if unavailable.",
    "unique": "Unique target-to-citing-paper relations after the project's conservative deduplication.",
    "confirmed": "Relations marked database_confirmed, not full-text-confirmed citation intent.",
    "selected": "Unique relations flagged candidate_selected, including any unresolved discovery leads.",
    "selectedconfirmed": "Selected candidates whose relation is database_confirmed.",
    "selectedfulltext": "Selected candidates with at least one supplied full-text link; accessibility is not verified.",
    "deep": "Relations flagged selected_for_deep_read, not papers actually downloaded or read.",
    "unknownchron": "Unique relations with unknown or same_year_order_unknown chronology.",
    "unknownchron_selected": "Selected candidates with unresolved chronology.",
    "selected_years": "Year distribution of selected candidates only; missing years remain unknown.",
    "unique_across_target_papers": "All citing records converted to Paper and deduplicated across target boundaries.",
}

WARNINGS = [
    "These are descriptive database-metadata metrics, not positive citations, precision, recall, accuracy, or independent-team counts.",
    "Deep-read counts are allocated slots, and full-text counts are supplied links; neither establishes successful reading or positive impact.",
    "Cache hits and network attempts are reported separately. Different cache states cannot support a fair speed comparison; even warm-cache replay is not live API latency.",
    "A shared source snapshot and matched budgets must be established separately. Artifact hashes identify inputs but do not by themselves prove that the three source snapshots are identical.",
    "Set differences normalize existing paper_id namespaces. With a fixed cache and stable first IDs they are comparable; unmatched aliases across changing source records can otherwise appear as additions or losses.",
]


def normalized_paper_id(identifier: str) -> str:
    """Normalize an existing ID without guessing identity from a paper title."""
    namespace, separator, value = identifier.strip().partition(":")
    if not separator:
        return identifier.strip()
    namespace = namespace.casefold()
    value = value.strip()
    if namespace == "doi":
        value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I).casefold()
    elif namespace == "arxiv":
        value = re.sub(r"^(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", "", value, flags=re.I)
        value = re.sub(r"\.pdf$", "", value, flags=re.I)
        value = re.sub(r"v\d+$", "", value, flags=re.I).casefold()
    elif namespace in {"openalex", "oa"}:
        namespace, value = "openalex", value.rstrip("/").rsplit("/", 1)[-1].upper()
    elif namespace in {"semantic_scholar", "s2"}:
        namespace, value = "semantic_scholar", value.casefold()
    return f"{namespace}:{value}"


def _as_paper(citing: CitingPaper) -> Paper:
    """Remove relation-only fields so deduplication can cross target boundaries."""
    return Paper.model_validate({key: value for key, value in citing.model_dump().items() if key in Paper.model_fields})


def _year_counts(rows: list[CitingPaper]) -> dict[str, int]:
    values = Counter(str(paper.year) if paper.year is not None else "unknown" for paper in rows if paper.candidate_selected)
    return dict(sorted(values.items(), key=lambda item: (item[0] == "unknown", item[0])))


def _is_unknown_chronology(paper: CitingPaper) -> bool:
    return paper.chronological_order in {"unknown", "same_year_order_unknown"}


def _count_target(rows: list[CitingPaper], coverage: dict[str, Any]) -> dict[str, Any]:
    selected = [paper for paper in rows if paper.candidate_selected]
    raw = coverage.get("raw_records")
    if type(raw) is not int or raw < 0:
        raw = None
    return {
        "raw": raw,
        "unique": len(rows),
        "confirmed": sum(paper.relation_status == "database_confirmed" for paper in rows),
        "selected": len(selected),
        "selectedconfirmed": sum(paper.relation_status == "database_confirmed" for paper in selected),
        "selectedfulltext": sum(bool(paper.full_text_candidates) for paper in selected),
        "deep": sum(paper.selected_for_deep_read for paper in rows),
        "unknownchron": sum(_is_unknown_chronology(paper) for paper in rows),
        "unknownchron_selected": sum(_is_unknown_chronology(paper) for paper in selected),
        "selected_years": _year_counts(rows),
    }


def load_run(directory: Path, label: str) -> dict[str, Any]:
    """Validate the three envelopes and retain models internally for comparisons."""
    directory = directory.resolve()
    envelopes: dict[str, Envelope[Any]] = {}
    hashes = {}
    artifact_paths = []
    for name in ("manifest", "coverage", "citing_papers"):
        path = directory / f"{name}.json"
        content = path.read_bytes()
        envelopes[name] = Envelope[Any].model_validate_json(content)
        hashes[path.name] = hashlib.sha256(content).hexdigest()
        artifact_paths.append(path)
    run_ids = {envelope.run_id for envelope in envelopes.values()}
    if len(run_ids) != 1:
        raise ValueError(f"{directory}: input artifacts have different run_id values")
    manifest = envelopes["manifest"].data
    coverage = envelopes["coverage"].data
    groups = envelopes["citing_papers"].data
    if not all(isinstance(value, dict) for value in (manifest, coverage, groups)):
        raise ValueError(f"{directory}: manifest, coverage and citing_papers data must be objects")

    targets: dict[str, list[CitingPaper]] = {}
    target_metrics = {}
    warnings = []
    for original_target, raw_rows in groups.items():
        if not isinstance(raw_rows, list):
            raise ValueError(f"{directory}: target {original_target} must contain a list")
        target_id = normalized_paper_id(original_target)
        if target_id in targets:
            raise ValueError(f"{directory}: duplicate normalized target ID {target_id}")
        rows = [CitingPaper.model_validate(row) for row in raw_rows]
        if any(normalized_paper_id(paper.target_paper_id) != target_id for paper in rows):
            raise ValueError(f"{directory}: citing record target does not match its group {target_id}")
        if any(paper.selected_for_deep_read and (not paper.candidate_selected or paper.relation_status != "database_confirmed") for paper in rows):
            raise ValueError(f"{directory}: deep-read selection requires a confirmed selected candidate")
        unique = deduplicate_papers(rows)
        if len(unique) != len(rows):
            warnings.append(f"{target_id}: duplicate saved relations were consolidated before counting.")
        targets[target_id] = unique
        source_coverage = coverage.get(original_target, {})
        target_metrics[target_id] = _count_target(unique, source_coverage if isinstance(source_coverage, dict) else {})
        if target_metrics[target_id]["raw"] is None:
            warnings.append(f"{target_id}: pre-deduplication raw_records is unavailable and remains null.")

    all_rows = [paper for rows in targets.values() for paper in rows]
    totals = {
        key: sum(metrics[key] for metrics in target_metrics.values())
        for key in ("unique", "confirmed", "selected", "selectedconfirmed", "selectedfulltext", "deep", "unknownchron", "unknownchron_selected")
    }
    raw_counts = [metrics["raw"] for metrics in target_metrics.values()]
    totals["raw"] = sum(raw_counts) if all(value is not None for value in raw_counts) else None
    totals["selected_years"] = _year_counts(all_rows)
    totals["unique_across_target_papers"] = len(deduplicate_papers([_as_paper(paper) for paper in all_rows]))

    if "duration_seconds" not in manifest:
        warnings.append("manifest.duration_seconds is unavailable; total wall-clock duration remains unknown.")
    if manifest.get("strategy") and manifest["strategy"] != label:
        warnings.append(f"Input is labelled {label}, but manifest.strategy={manifest['strategy']}.")
    runtime = {
        key: manifest.get(key)
        for key in ("network_attempts", "cache_hits", "duration_seconds", "request_budget", "time_budget_seconds")
    }
    summary = {
        "run_id": next(iter(run_ids)), "directory": str(directory),
        "created_at": envelopes["manifest"].created_at.isoformat(),
        "mode": manifest.get("mode"), "strategy": manifest.get("strategy"),
        "cutoff_date": manifest.get("cutoff_date"), "status": manifest.get("status"),
        "runtime": runtime, "per_target": target_metrics, "totals": totals,
        "input_sha256": hashes, "warnings": warnings,
    }
    return {"summary": summary, "targets": targets, "artifact_paths": artifact_paths}


def _ids(rows: list[CitingPaper], *, selected: bool = False) -> set[str]:
    return {
        normalized_paper_id(paper.paper_id)
        for paper in rows
        if (paper.candidate_selected if selected else paper.relation_status == "database_confirmed")
    }


def compare_pair(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Report actual normalized ID sets, not inferred recall or precision gains."""
    result = {}
    for target_id in sorted(before["targets"].keys() | after["targets"].keys()):
        previous = before["targets"].get(target_id, [])
        current = after["targets"].get(target_id, [])
        added = sorted(_ids(current) - _ids(previous))
        lost = sorted(_ids(previous) - _ids(current))
        selected_added = sorted(_ids(current, selected=True) - _ids(previous, selected=True))
        result[target_id] = {
            "present_before": target_id in before["targets"],
            "present_after": target_id in after["targets"],
            "confirmed_added": {"count": len(added), "paper_ids": added},
            "confirmed_lost": {"count": len(lost), "paper_ids": lost},
            "selected_added": {"count": len(selected_added), "paper_ids": selected_added},
        }
    return result


def build_comparison(runs: dict[str, dict[str, Any]]) -> Envelope[dict[str, Any]]:
    summaries = [run["summary"] for run in runs.values()]

    def same_known(values: list[Any]) -> bool:
        return bool(values) and all(value is not None for value in values) and len(set(values)) == 1

    conditions = {
        "same_cutoff": same_known([summary["cutoff_date"] for summary in summaries]),
        "same_target_ids": all(set(run["targets"]) == set(runs["baseline"]["targets"]) for run in runs.values()),
        "same_request_budget": same_known([summary["runtime"]["request_budget"] for summary in summaries]),
        "same_time_budget": same_known([summary["runtime"]["time_budget_seconds"] for summary in summaries]),
        "source_snapshot_equality_verified_by_this_script": False,
    }
    warnings = list(WARNINGS)
    if not all(conditions[key] for key in ("same_cutoff", "same_target_ids", "same_request_budget", "same_time_budget")):
        warnings.append("Cutoff, target set or configured budgets differ: additions/losses are descriptive, not a controlled single-factor result.")
    return Envelope[dict[str, Any]](
        run_id="comparison", created_at=datetime.now(UTC), data={
            "metric_definitions": METRIC_DEFINITIONS,
            "runs": {label: run["summary"] for label, run in runs.items()},
            "comparisons": {
                "baseline_to_multisource": compare_pair(runs["baseline"], runs["multisource"]),
                "multisource_to_enhanced": compare_pair(runs["multisource"], runs["enhanced"]),
            },
            "comparability": conditions, "warnings": warnings,
        },
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", required=True, type=Path, help="Baseline run directory")
    parser.add_argument("--multisource", required=True, type=Path, help="Multi-source run directory")
    parser.add_argument("--enhanced", required=True, type=Path, help="Enhanced run directory")
    parser.add_argument("--output", required=True, type=Path, help="Output comparison JSON envelope")
    args = parser.parse_args(argv)
    try:
        runs = {label: load_run(getattr(args, label), label) for label in ("baseline", "multisource", "enhanced")}
        output = args.output.resolve()
        if any(output in run["artifact_paths"] for run in runs.values()):
            raise ValueError("Comparison output must not overwrite an input artifact")
        comparison = build_comparison(runs)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(comparison.model_dump_json(indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(output), "run_id": comparison.run_id}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
