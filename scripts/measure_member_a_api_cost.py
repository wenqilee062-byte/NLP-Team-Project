"""Measure one bounded shared live citation workload, then replay its cache.

This is not three independent end-to-end strategy timings. Shared operations
are charged once to the actual experiment and attributed to each strategy that
needs them. No response from earlier data or another run enters the new cache.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scholar_a.cli import load_config, load_env_file
from scholar_a.http import JsonHttpClient, SourceError
from scholar_a.models import Envelope, Paper
from scholar_a.normalize import doi_key
from scholar_a.pipeline import Pipeline
from scholar_a.sources import OpenAlexSource, SemanticScholarSource

STRATEGIES = ("baseline", "multisource", "enhanced")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def save(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_plan(papers: list[Paper], config: dict) -> list[dict]:
    """Interleave sources using a fixed per-target rotation, without randomness."""
    if len(papers) != 4 or len({p.paper_id for p in papers}) != 4:
        raise ValueError("Exactly four distinct frozen representatives are required")
    groups = []
    for i, paper in enumerate(papers):
        oa, s2 = paper.external_ids.get("openalex"), paper.external_ids.get("semantic_scholar")
        if not oa or not s2:
            raise ValueError("All targets need frozen OpenAlex and Semantic Scholar identifiers")
        anchor = next((a for a in config["anchors"] if doi_key(a["doi"]) == paper.external_ids.get("doi")), None)
        queries = list(dict.fromkeys((anchor or {}).get("aliases", [paper.title])))[:2]
        ops = [dict(kind="oa_incoming", source="openalex", identifier=oa, limit=20,
                    strategies=list(STRATEGIES)),
               dict(kind="s2_incoming", source="semantic_scholar", identifier=s2, limit=20,
                    strategies=list(STRATEGIES[1:]))]
        ops.extend(dict(kind="oa_search", source="openalex", query=q, limit=5,
                        strategies=["enhanced"]) for q in queries)
        rotation = i % len(ops)
        ops = ops[rotation:] + ops[:rotation]
        for op in ops:
            op["target_paper_id"] = paper.paper_id
        groups.append(ops)
    # Round-robin targets as well as rotating within each target.
    plan = [group[i] for i in range(max(map(len, groups))) for group in groups if i < len(group)]
    for i, op in enumerate(plan, 1):
        op["operation_id"] = f"C{i:02d}"
    return plan


def perform(op: dict, oa: OpenAlexSource, s2: SemanticScholarSource) -> dict:
    if op["kind"] == "oa_incoming":
        # Matches the base pipeline: cutoff is applied during normalization,
        # not as an additional server-side filter, so this is the same workload.
        return oa.citing_works(op["identifier"], limit=op["limit"])
    if op["kind"] == "s2_incoming":
        return s2.citations(op["identifier"], limit=op["limit"])
    if op["kind"] == "oa_search":
        return oa.search_works(op["query"], limit=op["limit"])
    raise ValueError("Unknown operation kind")


def execute_plan(plan: list[dict], client: JsonHttpClient, progress=False) -> dict:
    oa = OpenAlexSource(client, os.getenv("OPENALEX_API_KEY") or None)
    s2 = SemanticScholarSource(client, os.getenv("SEMANTIC_SCHOLAR_API_KEY") or os.getenv("S2_API_KEY") or None)
    rows = []
    started = time.perf_counter()
    for op in plan:
        event_start, attempts, hits = len(client.events), client.request_count, client.cache_hits
        tick = time.perf_counter()
        row = {**op, "status": "ok", "error_code": None}
        try:
            response = perform(op, oa, s2)
            batch = response.get("results", response.get("data"))
            if not isinstance(batch, list):
                raise SourceError("Invalid list response", code="invalid_response")
            row.update(response_sha256=digest(response), raw_record_count=len(batch),
                       source_reports_complete=response.get("complete"),
                       source_stop_reason=response.get("reason"), next_offset=response.get("next"))
        except SourceError as error:
            row.update(status="failed", error_code=error.code, response_sha256=None,
                       raw_record_count=None, source_reports_complete=None,
                       source_stop_reason=None, next_offset=None)
        row.update(elapsed_seconds=round(time.perf_counter() - tick, 6),
                   network_attempts=client.request_count - attempts, cache_hits=client.cache_hits - hits)
        events = client.events[event_start:]
        row["network_response_seconds"] = round(sum(e.get("elapsed_seconds", 0)
                                                   for e in events if e["event"] in {"response", "request_failed"}), 6)
        row["wait_seconds"] = round(sum(e.get("seconds", 0) for e in events if e["event"] == "wait"), 6)
        row["http_status_counts"] = dict(Counter(str(e["status_code"]) for e in events if e["event"] == "response"))
        row["events"] = events
        rows.append(row)
        if progress:
            print(json.dumps({k: row[k] for k in ("operation_id", "kind", "status", "error_code", "elapsed_seconds", "network_attempts")}), flush=True)
    return {"elapsed_seconds": round(time.perf_counter() - started, 6),
            "network_attempts": client.request_count, "cache_hits": client.cache_hits, "operations": rows}


def attribute_costs(observation: dict) -> dict:
    output = {}
    for strategy in STRATEGIES:
        rows = [r for r in observation["operations"] if strategy in r["strategies"]]
        output[strategy] = {
            "operation_ids": [r["operation_id"] for r in rows], "logical_operations": len(rows),
            "successful_operations": sum(r["status"] == "ok" for r in rows),
            "failed_operations": sum(r["status"] == "failed" for r in rows),
            **{key: round(sum(r[key] for r in rows), 6) for key in
               ("network_attempts", "cache_hits", "elapsed_seconds", "network_response_seconds", "wait_seconds")},
            "time_definition": "sum of measured shared-operation durations, not end-to-end strategy runtime",
        }
    return output


def compare_replay(cold: dict, warm: dict) -> dict:
    if [r["operation_id"] for r in cold["operations"]] != [r["operation_id"] for r in warm["operations"]]:
        raise ValueError("Replay operation order differs")
    rows = [{"operation_id": a["operation_id"], "cold_status": a["status"], "warm_status": b["status"],
             "successful_response_identical": (a["response_sha256"] == b["response_sha256"]
                                                if a["status"] == b["status"] == "ok" else None)}
            for a, b in zip(cold["operations"], warm["operations"], strict=True)]
    all_success = all(r["successful_response_identical"] is True for r in rows)
    return {"operations": rows, "all_operations_successful_and_identical": all_success,
            "warm_network_attempts": warm["network_attempts"],
            "observed_workload_speed_ratio": round(cold["elapsed_seconds"] / warm["elapsed_seconds"], 3)
            if all_success and warm["elapsed_seconds"] > 0 else None,
            "ratio_scope": "one observed cold retrieval vs one local cache replay; not a population estimate or standalone algorithm speedup"}


def normalize_strategies(config: dict, papers: list[Paper], cache: Path, output: Path) -> dict:
    summaries = {}
    for strategy in STRATEGIES:
        with JsonHttpClient(cache, max_requests=0, max_seconds=600, offline=True, retries=0) as client:
            pipeline = Pipeline(config, client, output / strategy, mode="full", strategy=strategy)
            rows = {paper.paper_id: pipeline.citations(paper) for paper in papers}
            all_rows = [row for group in rows.values() for row in group]
            summaries[strategy] = {
                "unique_relations": len(all_rows),
                "database_confirmed": sum(p.relation_status == "database_confirmed" for p in all_rows),
                "candidate_selected": sum(p.candidate_selected for p in all_rows),
                "deep_read_allocated": sum(p.selected_for_deep_read for p in all_rows),
                "network_attempts": client.request_count, "cache_hits": client.cache_hits,
                "issues": pipeline.issues,
                "per_target": pipeline.coverage,
            }
            save(output / f"{strategy}-citing-papers.json", {"schema_version": "0.1", "run_role": "experiment",
                 "data": {key: [row.model_dump(mode="json") for row in group] for key, group in rows.items()}})
    return summaries


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/20261206-enriched/representative_papers.json"))
    parser.add_argument("--config", type=Path, default=Path("configs/chen_lu.toml"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--proxy")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Choose a new experiment directory; existing data is never overwritten")
    config = load_config(args.config)
    if "discovery_limit" in config or config["candidate_limit"] != 20:
        parser.error("This experiment requires the base top-20 discovery config")
    source_bytes = args.source.read_bytes()
    envelope = Envelope[list[Paper]].model_validate_json(source_bytes)
    papers = envelope.data
    plan = build_plan(papers, config)
    args.output.mkdir(parents=True, exist_ok=False)
    cache = args.output / "http-cache"
    protocol = {
        "artifact_type": "member_a_shared_live_api_cost_experiment", "run_role": "experiment",
        "created_at": datetime.now(UTC).isoformat(), "source_run_id": envelope.run_id,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "config_sha256": hashlib.sha256(args.config.read_bytes()).hexdigest(),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "cutoff_date": config["cutoff_date"], "cutoff_application": "post-retrieval normalization, matching base pipeline",
        "python": platform.python_version(), "platform": platform.system(), "machine": platform.machine(),
        "budget": {"max_network_attempts": 40, "max_elapsed_seconds": 600, "retries": 0, "timeout_seconds": 20},
        "ordering": "round-robin targets; within-target operation list rotated by target index",
        "currency_cost": None, "currency_cost_reason": "billing/quota consumption not observed",
        "llm_calls": 0, "llm_tokens": 0, "plan": plan,
        "scope": "citation discovery only; excludes identity, publications, target resolution, full-text reading and models",
    }
    save(args.output / "protocol.json", protocol)  # Freeze before any network.
    load_env_file(Path(__file__).resolve().parents[1] / ".env")
    key_presence = {"openalex_key_present": bool(os.getenv("OPENALEX_API_KEY")),
                    "semantic_scholar_key_present": bool(os.getenv("SEMANTIC_SCHOLAR_API_KEY") or os.getenv("S2_API_KEY"))}
    print(json.dumps({"protocol_frozen": True, "logical_operations": len(plan), **key_presence}), flush=True)
    with JsonHttpClient(cache, max_requests=40, max_seconds=600, timeout=20, retries=0, proxy=args.proxy) as client:
        cold = execute_plan(plan, client, progress=True)
    save(args.output / "cold-observation.json", cold)
    with JsonHttpClient(cache, max_requests=0, max_seconds=600, offline=True, retries=0) as client:
        warm = execute_plan(plan, client)
    save(args.output / "warm-observation.json", warm)
    replay = compare_replay(cold, warm)
    normalized = normalize_strategies(config, papers, cache, args.output)
    cache_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(cache.glob("*.json"))}
    report = {
        "protocol_sha256": hashlib.sha256((args.output / "protocol.json").read_bytes()).hexdigest(),
        **key_presence, "cold_actual_network_attempts": cold["network_attempts"], "cold_cache_hits": cold["cache_hits"],
        "cold_elapsed_seconds": cold["elapsed_seconds"], "warm_elapsed_seconds": warm["elapsed_seconds"],
        "strategy_attributed_costs": attribute_costs(cold), "replay_comparison": replay,
        "normalization_from_shared_snapshot": normalized, "cache_file_sha256": cache_hashes,
        "limitations": [
            "Shared operation subsets overlap: never sum strategy costs as actual experiment cost.",
            "Only one live observation; network/load/source changes prevent general speed claims.",
            "Retries disabled: 401/403/429/other failures are recorded, not bypassed.",
            "A failure is missing evidence, not zero true citations. Uncached failures become offline misses.",
            "Metadata counts are not human precision/recall or positive citation evidence.",
            "No currency cost was measured; LLM calls/tokens alone are exactly zero.",
            "This new snapshot may differ from the older published comparison; formal queues are unchanged.",
        ],
    }
    save(args.output / "report.json", report)
    print(json.dumps({"finished": True, "actual_requests": cold["network_attempts"],
                      "cold_seconds": cold["elapsed_seconds"], "warm_seconds": warm["elapsed_seconds"],
                      "successful_operations": sum(r["status"] == "ok" for r in cold["operations"]),
                      "replay_all_successful_identical": replay["all_operations_successful_and_identical"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
