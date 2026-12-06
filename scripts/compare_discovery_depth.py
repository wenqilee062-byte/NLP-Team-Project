"""Compare OpenAlex discovery depths using one frozen run, without retrieval.

Example: python scripts/compare_discovery_depth.py --run-dir runs/paged-experiment
         --output reports/discovery-depth.json

This derives two metadata selections; it does not create a new retrieval run,
change a formal handoff queue, or measure precision, recall or performance.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.models import CitingPaper, Envelope, Paper  # noqa: E402
from scholar_a.normalize import doi_key  # noqa: E402
from scholar_a.pipeline import Pipeline  # noqa: E402


DEEP_LIMITS = {
    "10.18653/v1/2021.acl-long.198": 10,
    "10.18653/v1/d18-1299": 10,
    "10.1609/aaai.v34i05.6250": 5,
    "10.18653/v1/2021.naacl-main.441": 5,
}
INPUT_FILES = ("representative_papers.json", "source_snapshots.json", "run_config.json")
WARNINGS = [
    "Derived experiment only: both arms reuse one frozen source run; neither arm is another real network run or an approved handoff queue.",
    "Only the saved OpenAlex incoming results prefix changes. Full saved results are bounded observed records, not the complete citation universe.",
    "Metadata counts and selection changes do not establish precision, recall, accuracy, positive impact or performance improvement.",
    "Full-text metrics count supplied links, not accessible documents or completed reading. Deep-read flags are hypothetical allocations in this derived comparison.",
    "Missing snapshots remain unavailable in both arms; absence does not establish zero citations or successful target resolution.",
    "Relation IDs use the current pipeline's stable citing IDs. Different first-seen aliases can appear as ID changes; they are not proof of newly discovered distinct papers.",
]
METRIC_DEFINITIONS = {
    "normalized_raw_records": "Normalized pre-deduplication pool size; separate raw_inputs report actual saved/replayed API row counts.",
    "unique": "Unique target-to-citing-paper relations after the current pipeline's conservative deduplication.",
    "confirmed": "Database-confirmed relations, not full-text-confirmed citation intent.",
    "selected": "Derived candidate selections, at most 20 per target.",
    "fulltext": "Unique relations with at least one supplied full-text link; access was not tested.",
    "selectedfulltext": "Derived selected candidates with supplied full-text links.",
    "deep": "Derived deep-read slots, at most 10/10/5/5; does not mean anyone read them.",
    "unknownchrono": "Relations with unknown or same_year_order_unknown chronology.",
    "year_distributions": "Recorded years for all unique, selected and deep-read relations; missing years remain unknown.",
    "relation_ids": "Readable relation ID: target_paper_id + ' <- ' + citing_id; no title-based identity inference is added by this script.",
    "totals": "Sums across target-specific relations; a citing paper can contribute to more than one target.",
}


def _json_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class _NoNetworkClient:
    request_count = 0
    cache_hits = 0

    def __init__(self):
        self.events: list[dict] = []

    def get_json(self, *args, **kwargs):
        raise AssertionError("Frozen replay cannot access HTTP")


class _NoSourceCalls:
    def __getattr__(self, name):
        raise AssertionError(f"Frozen replay cannot invoke a source adapter: {name}")


class ReplayPipeline(Pipeline):
    """Reuse citations/normalization/ranking, replacing only operation execution.

    Deliberately do not call Pipeline.__init__: it reads process API-key values.
    No HTTP client or real source adapter is constructed, and call() never runs
    the supplied retrieval function. Missing operations remain explicit gaps.
    """

    def __init__(self, config: dict, snapshots: dict, started: datetime, arm: str, limit: int | None):
        self.config = copy.deepcopy(config)
        self.config.update(candidate_limit=20, deep_read_limit=10, total_deep_read_limit=30,
                           deep_read_limits=dict(DEEP_LIMITS))
        self.client = _NoNetworkClient()
        self.output_dir = Path("unused-derived-replay")
        self.mode, self.strategy, self.run_id = "full", "enhanced", arm
        self.started = started
        self.oa = self.s2 = _NoSourceCalls()
        self.operations: list[dict] = []
        self.raw: dict = {}
        self.issues: list[dict] = []
        self.timestamps: dict = {}
        self.coverage: dict = {}
        self.orcid_dois: list[str] = []
        self._snapshots, self._prefix_limit = snapshots, limit

    def call(self, name: str, function: Callable[[], dict], *, reason: str, target: str | None = None) -> dict | None:
        event = {"operation": name, "target": target, "network_attempts": 0, "derived_replay": True}
        snapshot = self._snapshots.get(name)
        response = snapshot.get("response") if snapshot else None
        if not isinstance(response, dict):
            code = "snapshot_missing" if snapshot is None else "snapshot_invalid_response"
            event.update(status="unavailable", reason=code, source_response_sha256=None, replayed_response_sha256=None)
            self.operations.append(event)
            self.issues.append({"operation": name, "target": target, "reason": code})
            return None
        response = copy.deepcopy(response)
        event.update(status="replayed", source_response_sha256=_json_hash(response))
        is_incoming_oa = name.startswith("citing_openalex_")
        list_key = "data" if name.startswith("citing_s2_") else "results"
        expects_rows = is_incoming_oa or name.startswith(("citing_s2_", "search_openalex_"))
        if expects_rows or list_key in response:
            rows = response.get(list_key)
            if not isinstance(rows, list):
                event.update(status="unavailable", reason="snapshot_invalid_rows", replayed_response_sha256=None)
                self.operations.append(event)
                self.issues.append({"operation": name, "target": target, "reason": "snapshot_invalid_rows"})
                return None
            event["raw_range"] = {
                "list_field": list_key, "saved_rows": len(rows), "start_index_inclusive": 0,
                "end_index_exclusive": min(len(rows), self._prefix_limit) if is_incoming_oa and self._prefix_limit is not None else len(rows),
                "saved_complete": response.get("complete"), "saved_reason": response.get("reason"),
                "saved_total": response.get("total"), "saved_pages": response.get("pages"),
            }
            if is_incoming_oa and self._prefix_limit is not None:
                # All other raw-response fields remain identical. Saved coverage
                # metadata belongs to the source run, not to this prefix arm.
                response["results"] = rows[:self._prefix_limit]
            event["raw_range"]["replayed_rows"] = len(response[list_key])
        event["replayed_response_sha256"] = _json_hash(response)
        stamp = snapshot.get("operation", {}).get("time")
        try:
            recorded_time = datetime.fromisoformat(stamp) if isinstance(stamp, str) else self.started
            if recorded_time.tzinfo is None:
                recorded_time = self.started
        except ValueError:
            recorded_time = self.started
        self.timestamps[name] = recorded_time
        self.operations.append(event)
        return response


def _relation_id(paper: CitingPaper) -> str:
    return f"{paper.target_paper_id} <- {paper.citing_id}"


def _years(rows: list[CitingPaper]) -> dict[str, int]:
    return dict(sorted(Counter(str(p.year) if p.year is not None else "unknown" for p in rows).items()))


def _metrics(rows: list[CitingPaper], raw_count: int) -> dict:
    selected = [p for p in rows if p.candidate_selected]
    deep = [p for p in rows if p.selected_for_deep_read]
    unresolved = {"unknown", "same_year_order_unknown"}
    return {
        "normalized_raw_records": raw_count, "unique": len(rows),
        "confirmed": sum(p.relation_status == "database_confirmed" for p in rows),
        "selected": len(selected), "selectedconfirmed": sum(p.relation_status == "database_confirmed" for p in selected),
        "fulltext": sum(bool(p.full_text_candidates) for p in rows),
        "selectedfulltext": sum(bool(p.full_text_candidates) for p in selected), "deep": len(deep),
        "unknownchrono": sum(p.chronological_order in unresolved for p in rows),
        "unknownchrono_selected": sum(p.chronological_order in unresolved for p in selected),
        "year_distributions": {"unique": _years(rows), "selected": _years(selected), "deep": _years(deep)},
    }


def _load_inputs(run_dir: Path) -> tuple[dict, list[Paper], dict, dict, datetime]:
    envelopes, hashes = {}, {}
    for filename in INPUT_FILES:
        content = (run_dir / filename).read_bytes()
        envelopes[filename] = Envelope[Any].model_validate_json(content)
        hashes[filename] = hashlib.sha256(content).hexdigest()
    if len({item.run_id for item in envelopes.values()}) != 1:
        raise ValueError("Input files must share one run_id")
    config = envelopes["run_config.json"].data
    raw_snapshots = envelopes["source_snapshots.json"].data
    representatives = envelopes["representative_papers.json"].data
    if not isinstance(config, dict) or not isinstance(raw_snapshots, dict) or not isinstance(representatives, list):
        raise ValueError("Expected config/snapshots objects and a representative-paper list")
    targets = [Paper.model_validate(value) for value in representatives]
    if not targets or len(targets) > 4 or len({p.paper_id for p in targets}) != len(targets):
        raise ValueError("Expected one to four distinct saved representatives")
    target_dois = [doi_key(p.external_ids.get("doi", "")) for p in targets]
    if any(doi not in DEEP_LIMITS for doi in target_dois) or len(set(target_dois)) != len(target_dois):
        raise ValueError("Saved representatives must match distinct team-approved DOI targets")
    snapshots = {}
    for snapshot in raw_snapshots.values():
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("operation"), dict):
            raise ValueError("Snapshot requires operation metadata")
        operation = snapshot["operation"].get("operation")
        if not isinstance(operation, str) or not operation or operation in snapshots:
            raise ValueError("Snapshot operation names must be nonempty and unique")
        snapshots[operation] = snapshot
    source = {
        "run_id": envelopes["run_config.json"].run_id, "directory": str(run_dir),
        "input_sha256": hashes, "source_run_sha256": _json_hash(hashes),
        "hash_scope": "SHA256 of sorted input-filename-to-SHA256 mapping for the three frozen inputs; not a hash of every run artifact.",
        "created_at": envelopes["source_snapshots.json"].created_at.isoformat(),
        "saved_configuration": {key: config.get(key) for key in (
            "run_role", "discovery_limit", "source_page_size", "discovery_max_pages",
            "candidate_limit", "deep_read_limits", "total_deep_read_limit",
        )},
    }
    return source, targets, snapshots, config, envelopes["source_snapshots.json"].created_at


def build_comparison(run_dir: Path) -> dict:
    run_dir = run_dir.resolve()
    source, targets, snapshots, config, started = _load_inputs(run_dir)
    variants, operation_hashes = {}, {}
    for arm, prefix in (("first_20", 20), ("full_saved", None)):
        pipeline = ReplayPipeline(config, snapshots, started, arm, prefix)
        groups, per_target = {}, {}
        for target in targets:
            rows = pipeline.citations(target.model_copy(deep=True))
            target_id = target.paper_id
            deep_limit = DEEP_LIMITS[doi_key(target.external_ids["doi"])]
            if sum(p.candidate_selected for p in rows) > 20 or sum(p.selected_for_deep_read for p in rows) > deep_limit:
                raise ValueError("Replay selection exceeded the fixed candidate/deep-read allocation")
            groups[target_id] = rows
            per_target[target_id] = {
                "title": target.title, "deep_read_limit": deep_limit,
                "metrics": _metrics(rows, pipeline.coverage[target_id]["raw_records"]),
                "raw_inputs": [event for event in pipeline.operations if event["target"] == target_id],
                "selected_relation_ids": sorted(_relation_id(p) for p in rows if p.candidate_selected),
                "deep_relation_ids": sorted(_relation_id(p) for p in rows if p.selected_for_deep_read),
            }
        all_rows = [p for group in groups.values() for p in group]
        variants[arm] = {
            "per_target": per_target,
            "totals": _metrics(all_rows, sum(pipeline.coverage[p.paper_id]["raw_records"] for p in targets)),
            "issues": pipeline.issues, "network_attempts": 0, "http_cache_hits": 0,
        }
        operation_hashes[arm] = {
            event["operation"]: {"status": event["status"], "hash": event["replayed_response_sha256"]}
            for event in pipeline.operations if not event["operation"].startswith("citing_openalex_")
        }
    changes = {}
    for target in targets:
        arms = [variants[name]["per_target"][target.paper_id] for name in ("first_20", "full_saved")]
        differences = {}
        for label, field in (("selected", "selected_relation_ids"), ("deep", "deep_relation_ids")):
            before, after = (set(arm[field]) for arm in arms)
            differences[label] = {"added": sorted(after - before), "removed": sorted(before - after), "unchanged_count": len(before & after)}
        changes[target.paper_id] = differences
    fixed_equal = operation_hashes["first_20"] == operation_hashes["full_saved"]
    if not fixed_equal:
        raise ValueError("Replay arms consumed different fixed operations/responses")
    return {
        "schema_version": "0.1", "artifact_type": "discovery_depth_comparison", "derived_experiment": True,
        "created_at": datetime.now(UTC).isoformat(), "source": source,
        "network_attempts": 0, "llm_calls": 0, "reads_credentials": False, "modifies_formal_queue": False,
        "design": {
            "varying_field": "citing_openalex_<target>.response.results", "arms": ["first_20", "full_saved"],
            "fixed_strategy": "enhanced", "candidate_limit_per_target": 20, "deep_read_limits": DEEP_LIMITS,
            "total_deep_read_limit": 30, "cutoff_date": config.get("cutoff_date"),
            "same_fixed_operation_responses": fixed_equal, "fixed_operation_hashes": operation_hashes["first_20"],
            "four_team_targets_present": len(targets) == 4,
            "saved_coverage_metadata_not_recomputed": True,
            "timestamp_policy": "Replay provenance uses saved operation time or source envelope time, not a new retrieval time.",
            "code_sha256": {
                name: hashlib.sha256((Path(__file__).resolve().parents[1] / "src" / "scholar_a" / name).read_bytes()).hexdigest()
                for name in ("pipeline.py", "normalize.py", "ranking.py")
            } | {"compare_discovery_depth.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        },
        "variants": variants, "selection_changes": changes,
        "metric_definitions": METRIC_DEFINITIONS, "warnings": WARNINGS,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New report JSON file outside run directories")
    args = parser.parse_args(argv)
    try:
        run_dir, output = args.run_dir.resolve(), args.output.resolve()
        if output.exists():
            raise ValueError("Output already exists; choose a new report filename")
        if output == run_dir or run_dir in output.parents or any((parent / "manifest.json").is_file() for parent in output.parents):
            raise ValueError("Derived reports must not be written inside a run directory")
        comparison = build_comparison(run_dir)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as stream:
            json.dump(comparison, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(output), "derived_experiment": True, "network_attempts": 0}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
