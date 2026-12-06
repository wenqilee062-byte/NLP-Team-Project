"""Balanced, network-denied repeated trials on one immutable public snapshot.

This benchmarks cache processing, not live API latency or citation quality.
Every measured trial starts a fresh Python process. All six permutations of the
three strategies balance their positions; three separate warmups are excluded.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import importlib.metadata
import itertools
import json
import os
from pathlib import Path
import platform
import socket
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ("baseline", "multisource", "enhanced")
SEMANTIC_FILES = ("scholar", "representative_papers", "publication_records", "citing_papers", "coverage")
CODE_FILES = tuple("src/scholar_a/" + name + ".py" for name in
                   ("cli", "pipeline", "http", "identity", "models", "normalize", "ranking", "sources", "refine", "handoff"))


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def snapshot(cache: Path) -> dict:
    files = sorted(cache.glob("*.json"))
    if not files:
        raise ValueError("Public cache has no JSON records")
    records = []
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if path.is_symlink() or raw.get("schema_version") != 1 or not isinstance(raw.get("response"), dict):
            raise ValueError("Expected regular version-1 JSON cache records")
        request = raw.get("request", {})
        if request.get("method") != "GET" or not isinstance(request.get("url"), str):
            raise ValueError("Invalid cache request identity")
        records.append({"file": path.name, "sha256": file_hash(path), "bytes": path.stat().st_size,
                        "request": request, "retrieved_at": raw.get("retrieved_at"),
                        "response_sha256": digest(raw["response"])})
    return {"file_count": len(records), "total_bytes": sum(row["bytes"] for row in records),
            "files": records, "sha256": digest(records)}


def plan() -> list[dict]:
    rows = [{"trial_id": "warmup-" + strategy, "phase": "warmup", "block": 0,
             "position": i, "strategy": strategy} for i, strategy in enumerate(STRATEGIES, 1)]
    for block, order in enumerate(itertools.permutations(STRATEGIES), 1):
        rows.extend({"trial_id": f"block-{block}-{position}-{strategy}", "phase": "measured",
                     "block": block, "position": position, "strategy": strategy}
                    for position, strategy in enumerate(order, 1))
    return rows


def deny_network() -> None:
    def blocked(*args, **kwargs):
        raise RuntimeError("Network/DNS forbidden in the offline controlled experiment")
    class BlockedSocket(socket.socket):
        def __init__(self, *args, **kwargs):
            blocked()
    socket.socket = BlockedSocket
    socket.create_connection = blocked
    socket.getaddrinfo = blocked


def clean_environment() -> dict[str, str]:
    names = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "TEMP", "TMP")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0")
    return env


def worker(config_path: Path, cache: Path, output: Path, result: Path, strategy: str) -> None:
    deny_network()
    started, cpu_started = time.perf_counter(), time.process_time()
    sys.path.insert(0, str(ROOT / "src"))
    from scholar_a.cli import load_config, validate_run
    from scholar_a.http import JsonHttpClient
    from scholar_a.pipeline import Pipeline

    config = load_config(config_path, max_requests=80, max_seconds=600)
    config["run_role"] = "experiment"
    # Do not invoke CLI main: it intentionally loads .env for live project runs.
    with JsonHttpClient(cache, max_requests=80, max_seconds=600,
                        retries=config["network_retries"], offline=True) as client:
        pipeline = Pipeline(config, client, output, mode="full", strategy=strategy)
        manifest = pipeline.run()
        execution_seconds = time.perf_counter() - started
        cpu_seconds = time.process_time() - cpu_started
        operations = [{key: value for key, value in row.items() if key != "time"} for row in pipeline.operations]
        events = [{key: value for key, value in row.items() if key != "timestamp"} for row in client.events]
        response_hashes = [{"operation": item["operation"]["operation"], "target": item["operation"]["target"],
                            "response_sha256": digest(item["response"])} for item in pipeline.raw.values()]
    validation = validate_run(output, config=config)
    data = {name: json.loads((output / f"{name}.json").read_text(encoding="utf-8"))["data"]
            for name in SEMANTIC_FILES}
    citing = [paper for group in data["citing_papers"].values() for paper in group]
    per_target = {target: {"relations": len(rows),
                           "database_confirmed": sum(row["relation_status"] == "database_confirmed" for row in rows),
                           "candidate_selected": sum(row["candidate_selected"] for row in rows),
                           "selected_for_deep_read": sum(row["selected_for_deep_read"] for row in rows)}
                  for target, rows in data["citing_papers"].items()}
    record = {"strategy": strategy, "worker_execution_seconds": execution_seconds,
              "worker_cpu_seconds": cpu_seconds, "manifest": manifest, "validation": validation,
              "counts": {"relations": len(citing),
                         "database_confirmed": sum(row["relation_status"] == "database_confirmed" for row in citing),
                         "candidate_selected": sum(row["candidate_selected"] for row in citing),
                         "selected_for_deep_read": sum(row["selected_for_deep_read"] for row in citing)},
              "per_target": per_target,
              "semantic_sha256": {name: digest(value) for name, value in data.items()},
              "operations": operations, "http_events": events, "responses": response_hashes,
              "operation_counts": dict(Counter(row["status"] for row in operations)),
              "http_event_counts": dict(Counter(row["event"] for row in events)),
              "network_guard": "socket_and_dns_denied", "environment_file_loaded": False}
    if manifest["network_attempts"] != 0 or manifest["status"] != "experiment_completed":
        raise ValueError("Trial must be offline and produce the expected four-paper experiment")
    write_json(result, record)


def describe(values: list[float]) -> dict:
    return {"n": len(values), "min": min(values), "median": statistics.median(values),
            "max": max(values), "mean": statistics.mean(values),
            "sample_standard_deviation": statistics.stdev(values) if len(values) > 1 else None}


def compare_responses(first: dict, second: dict) -> dict:
    maps = [{(row["operation"], row["target"]): row["response_sha256"] for row in trial["responses"]}
            for trial in (first, second)]
    common = sorted(maps[0].keys() & maps[1].keys(), key=str)
    mismatches = [{"operation": key[0], "target": key[1]} for key in common if maps[0][key] != maps[1][key]]
    return {"before": first["strategy"], "after": second["strategy"], "common_successful_operations": len(common),
            "all_common_responses_identical": not mismatches, "mismatches": mismatches}


def summarize(trials: list[dict]) -> dict:
    measured = [row for row in trials if row["phase"] == "measured"]
    strategies = {}
    for strategy in STRATEGIES:
        rows = [row for row in measured if row["strategy"] == strategy]
        if not rows:
            raise ValueError("Missing measured strategy")
        stable = len({digest(row["semantic_sha256"]) for row in rows}) == 1
        source_stable = len({digest(row["responses"]) for row in rows}) == 1
        counts_stable = len({digest(row["counts"]) for row in rows}) == 1
        if not all((stable, source_stable, counts_stable)):
            raise ValueError("Frozen repeated outputs or source payloads changed")
        strategies[strategy] = {
            "trials": len(rows), "counts": rows[0]["counts"], "per_target": rows[0]["per_target"],
            "semantic_output_stable": stable, "source_payloads_stable": source_stable,
            "semantic_sha256": rows[0]["semantic_sha256"],
            "process_wall_seconds": describe([row["process_wall_seconds"] for row in rows]),
            "worker_execution_seconds": describe([row["worker_execution_seconds"] for row in rows]),
            "worker_cpu_seconds": describe([row["worker_cpu_seconds"] for row in rows]),
            "manifest_duration_seconds": describe([row["manifest"]["duration_seconds"] for row in rows]),
            "network_attempts_each": [row["manifest"]["network_attempts"] for row in rows],
            "cache_hits_each": [row["manifest"]["cache_hits"] for row in rows],
            "operation_counts": rows[0]["operation_counts"], "http_event_counts": rows[0]["http_event_counts"],
            "distinct_successful_cache_records": len({event["cache_key"] for event in rows[0]["http_events"] if event["event"] == "cache_hit"}),
        }
    firsts = [next(row for row in measured if row["strategy"] == strategy) for strategy in STRATEGIES]
    comparisons = [compare_responses(a, b) for a, b in itertools.combinations(firsts, 2)]
    if any(not item["all_common_responses_identical"] for item in comparisons):
        raise ValueError("Common operation source payloads differ between strategies")
    increments = []
    for before, after in zip(STRATEGIES, STRATEGIES[1:]):
        left, right = strategies[before], strategies[after]
        additional_confirmed = right["counts"]["database_confirmed"] - left["counts"]["database_confirmed"]
        additional_hits = right["cache_hits_each"][0] - left["cache_hits_each"][0]
        increments.append({"before": before, "after": after,
                           "additional_database_confirmed_relations": additional_confirmed,
                           "additional_successful_cache_reads": additional_hits,
                           "additional_confirmed_per_additional_successful_cache_read": additional_confirmed / additional_hits if additional_hits > 0 else None,
                           "interpretation": "Descriptive frozen-snapshot metadata yield per successful logical cache read; not live requests, recall, or citation quality."})
    return {"strategies": strategies, "common_operation_comparisons": comparisons, "increments": increments}


def run(config: Path, cache: Path, output: Path, work: Path) -> dict:
    for path in (output, work):
        if path.exists():
            raise ValueError("Refusing to overwrite an existing experiment output or work directory")
    frozen = snapshot(cache)
    code_hashes = {name: file_hash(ROOT / name) for name in CODE_FILES}
    code_hashes["scripts/benchmark_member_a.py"] = file_hash(Path(__file__))
    output.mkdir(parents=True)
    work.mkdir(parents=True)
    started = datetime.now(UTC).isoformat()
    write_json(output / "protocol.json", {
        "schema_version": "0.1", "artifact_type": "member_a_controlled_offline_experiment",
        "started_at": started, "cache_snapshot": frozen, "config_sha256": file_hash(config),
        "code_sha256": code_hashes, "plan": plan(), "request_budget": 80, "time_budget_seconds": 600,
        "run_role": "experiment", "mode": "full", "cutoff_date": "2026-12-05",
        "warmups": 3, "measured_trials_per_strategy": 6,
        "order_method": "All six lexicographic permutations; no randomized seed. PYTHONHASHSEED=0.",
        "cache_state": "Same immutable complete cache directory for every trial, normal OS cache; no OS cache flushing.",
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "machine": platform.machine(), "processor": platform.processor(), "logical_cpu_count": os.cpu_count(),
                        "dependencies": {name: importlib.metadata.version(name) for name in ("pydantic", "httpx")}},
        "timer_definitions": {
            "process_wall_seconds": "Parent perf_counter around subprocess, includes Python startup, imports, pipeline, validation, fingerprint generation, result writing and process shutdown.",
            "worker_execution_seconds": "Child perf_counter before project imports through pipeline.run; excludes post-run validation and fingerprint generation.",
            "worker_cpu_seconds": "Child process_time over worker_execution interval; excludes waiting, subprocesses and post-run reporting.",
            "manifest_duration_seconds": "Existing pipeline UTC-wall duration, rounded to 0.001s; excludes imports/client construction and writing its final manifest."},
        "limitations": ["One Windows machine; CPU/filesystem not exclusively reserved. Results are six observations, not significance estimates.",
                        "Measures warm-cache processing only, never live HTTP latency or total internet retrieval cost.",
                        "Equal maximum budgets do not imply equal actual requests, payload sizes or operations.",
                        "Public snapshot contains successes only; offline cache misses are explicit failures, not timed replays of previous live errors.",
                        "Identity and publication stages use multiple sources in all three strategies; only incoming-citation discovery is ablated.",
                        "No human gold labels; confirmed means database relation, not positive impact or full-text verification."]})
    trials = []
    try:
        for trial in plan():
            label = trial["trial_id"]
            result_path = output / f"{label}.json"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", "--config", str(config.resolve()),
                   "--cache-dir", str(cache.resolve()), "--output", str((work / label).resolve()),
                   "--result", str(result_path.resolve()), "--strategy", trial["strategy"]]
            clock = time.perf_counter()
            completed = subprocess.run(cmd, cwd=ROOT, env=clean_environment(), capture_output=True, text=True,
                                       encoding="utf-8", timeout=660)
            elapsed = time.perf_counter() - clock
            if completed.returncode:
                (work / f"{label}-failure.log").write_text(completed.stdout + completed.stderr, encoding="utf-8")
                raise RuntimeError(f"Trial {label} failed; inspect its local log")
            row = json.loads(result_path.read_text(encoding="utf-8"))
            row.update(trial, process_wall_seconds=elapsed)
            write_json(result_path, row)
            trials.append(row)
            print(json.dumps({"trial": label, "wall_seconds": round(elapsed, 3), "counts": row["counts"]}), flush=True)
        if snapshot(cache) != frozen or any(file_hash(ROOT / name) != value for name, value in code_hashes.items()):
            raise RuntimeError("Cache or benchmark source changed during the experiment")
        report = {"schema_version": "0.1", "status": "completed", "started_at": started,
                  "finished_at": datetime.now(UTC).isoformat(), "measured_trials": 18, "warmup_trials": 3,
                  "network_attempts_total_including_warmups": sum(row["manifest"]["network_attempts"] for row in trials),
                  "llm_calls": 0, "paid_model_cost": 0, "api_usage_charge_this_offline_run": 0,
                  "cache_unchanged": True, "source_code_unchanged": True, "quality_metrics_computed": False,
                  "all_trials": [{key: row[key] for key in ("trial_id", "phase", "block", "position", "strategy")} for row in trials],
                  **summarize(trials)}
        write_json(output / "summary.json", report)
        return report
    except BaseException as error:
        write_json(output / "failure.json", {"status": "interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                                              "completed_trials": [row["trial_id"] for row in trials],
                                              "error_type": type(error).__name__, "finished_at": datetime.now(UTC).isoformat()})
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "configs/chen_lu.toml")
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "data/http-cache")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--result", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--strategy", choices=STRATEGIES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if args.result is None or args.strategy is None:
            parser.error("Worker requires result and strategy")
        worker(args.config, args.cache_dir, args.output, args.result, args.strategy)
    else:
        if args.work_dir is None:
            parser.error("--work-dir is required")
        run(args.config, args.cache_dir, args.output, args.work_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
