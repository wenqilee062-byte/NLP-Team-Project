"""Recompute the frozen member-A experiments without network, keys or .git.

The trust anchor is the exact validation artifact published in commit 80cbf00.
Historical HTTP observations are validated and attributed, never remeasured.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl  # Load its socket subclass before temporarily blocking socket creation.
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
ANCHOR = "data/20261206-evaluation-experiment-validation.json"
ANCHOR_SHA256 = "5e1b56d8e0923a08576b90c4a82d2f49469e1e054b26919333df87e08dd1137d"
LIVE = "data/20261206-api-cost-experiment"
EQUAL = "data/20261206-equal-request-experiment"
CONTROL = "data/20261206-controlled-experiments-v1/protocol.json"
SOURCE = "data/20261206-enriched/representative_papers.json"
CONFIG = "configs/chen_lu.toml"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def local(root: Path, relative: str) -> Path:
    path = Path(relative)
    require(not path.is_absolute() and ".." not in path.parts and not any(p.startswith(".") for p in path.parts),
            "Input path must be a public repository-relative file")
    resolved = (root / path).resolve()
    require(resolved.is_relative_to(root.resolve()), "Input escaped the source root")
    return resolved


@contextmanager
def offline_guard():
    """Block socket/DNS and exclude ambient secrets/proxies; restore on exit."""
    old_env = dict(os.environ)
    original = (socket.socket, socket.create_connection, socket.getaddrinfo)
    attempts = {"blocked_network_attempts": 0}
    def blocked(*args, **kwargs):
        attempts["blocked_network_attempts"] += 1
        raise RuntimeError("Network and DNS are forbidden in this offline replay")
    class BlockedSocket(original[0]):
        def __init__(self, *args, **kwargs):
            blocked()
    try:
        os.environ.clear()
        os.environ.update({k: v for k, v in old_env.items()
                           if k.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "COMSPEC", "PATHEXT"}})
        socket.socket, socket.create_connection, socket.getaddrinfo = BlockedSocket, blocked, blocked
        yield attempts
    finally:
        socket.socket, socket.create_connection, socket.getaddrinfo = original
        os.environ.clear()
        os.environ.update(old_env)


def validate_bundle(root: Path) -> dict[str, str]:
    """Validate only this experiment's dependencies, not later-edited docs."""
    require(sha(local(root, ANCHOR)) == ANCHOR_SHA256, "Published trust anchor changed")
    expected = read(local(root, ANCHOR))["artifact_sha256"]
    needed = {p: h for p, h in expected.items() if p.startswith((LIVE + "/", EQUAL + "/"))}
    for p in (CONTROL, "scripts/measure_member_a_api_cost.py", "scripts/compare_equal_request_budget.py"):
        needed[p] = expected[p]
    for p, h in needed.items():
        require(sha(local(root, p)) == h, "Frozen experiment input changed: " + p)
    # Cache inventory is closed: no substituted or additional unbound response.
    for folder in (LIVE, EQUAL):
        expected_names = {Path(p).name for p in needed if p.startswith(folder + "/http-cache/")}
        actual_names = {p.name for p in local(root, folder + "/http-cache").iterdir()}
        require(actual_names == expected_names, "Cache inventory differs from the frozen bundle")
    lp, ep = read(local(root, LIVE + "/protocol.json")), read(local(root, EQUAL + "/protocol.json"))
    require(ep["shared_protocol_sha256"] == sha(local(root, LIVE + "/protocol.json")), "Shared protocol binding differs")
    for name, key in ((SOURCE, "source_sha256"), (CONFIG, "config_sha256")):
        require(sha(local(root, name)) == lp[key] == ep[key], "Frozen source/config binding differs")
        needed[name] = lp[key]
    for name, expected_hash in read(local(root, CONTROL))["code_sha256"].items():
        require(sha(local(root, name)) == expected_hash, "Original processing code changed: " + name)
        needed[name] = expected_hash
    for name, protocol in (("scripts/measure_member_a_api_cost.py", lp), ("scripts/compare_equal_request_budget.py", ep)):
        require(needed[name] == protocol["script_sha256"], "Collection script binding differs")
    require(lp["currency_cost"] is None and ep["currency_cost"] is None, "Currency cost is not measured")
    needed[ANCHOR] = ANCHOR_SHA256
    return needed


def validate_observation(observation: dict, cache: Path, hashes: dict) -> None:
    """Cross-check history with events and URL-bound cache; never replay errors as success."""
    count = 0
    for op in observation["operations"]:
        require(op["status"] == "ok" and op["error_code"] is None,
                "A failed historical operation cannot be treated as a cached success")
        requests = [e for e in op["events"] if e["event"] == "request"]
        responses = [e for e in op["events"] if e["event"] == "response"]
        require(len(requests) == len(responses) == op["network_attempts"] == 1 and op["cache_hits"] == 0,
                "Historical request counts differ")
        url = requests[0]["url"]
        require(responses[0]["url"] == url and 200 <= responses[0]["status_code"] < 300,
                "Historical response identity or success differs")
        filename = hashlib.sha256(url.encode()).hexdigest() + ".json"
        require(filename in hashes and sha(cache / filename) == hashes[filename], "URL/cache hash differs")
        record = read(cache / filename)
        require(record["schema_version"] == 1 and record["request"] == {"method": "GET", "url": url},
                "Cached request identity differs")
        require(op.get("cache_file", filename) == filename, "Operation points to another cache")
        count += 1
    require(count == observation["network_attempts"] and observation["cache_hits"] == 0,
            "Historical total request count differs")


def load_script(root: Path, filename: str):
    spec = importlib.util.spec_from_file_location("member_a_replay_" + Path(filename).stem, local(root, filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Fail even if a future accidental caller tries the collection helper.
    module.load_env_file = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(".env loading forbidden"))
    return module


def rows_data(groups):
    return {t: [r.model_dump(mode="json") for r in rows] for t, rows in groups.items()}


def exact_data(actual, expected, name):
    require(actual == expected, "Recomputed normalized data differs: " + name)
    return {"all_fields_and_order_equal": True, "canonical_data_sha256": canonical(actual)}


def replay(root: Path, output: Path) -> dict:
    require(not output.exists() and not output.is_symlink(), "Choose a new output directory")
    started, timestamp = time.perf_counter(), datetime.now(UTC).isoformat()
    with offline_guard() as guard:
        inputs = validate_bundle(root)
        cost = load_script(root, "scripts/measure_member_a_api_cost.py")
        eq = load_script(root, "scripts/compare_equal_request_budget.py")
        from scholar_a.cli import load_config
        from scholar_a.http import JsonHttpClient
        from scholar_a.models import Envelope, Paper
        from scholar_a.pipeline import Pipeline
        config = load_config(local(root, CONFIG))
        source_envelope = Envelope[list[Paper]].model_validate_json(local(root, SOURCE).read_bytes())
        papers = source_envelope.data
        live, equal = local(root, LIVE), local(root, EQUAL)
        cold, lp, lr = read(live / "cold-observation.json"), read(live / "protocol.json"), read(live / "report.json")
        ep, er, new_pages = read(equal / "protocol.json"), read(equal / "report.json"), read(equal / "new-page-observations.json")
        require(source_envelope.run_id == lp["source_run_id"] and len(papers) == 4,
                "Source version or target count differs")
        require(config["cutoff_date"] == lp["cutoff_date"] == ep["cutoff_date"], "Cutoff binding differs")
        for name, expected_hash in inputs.items():
            if name.startswith("src/scholar_a/"):
                loaded = sys.modules.get("scholar_a." + Path(name).stem)
                if loaded is not None:
                    require(sha(Path(loaded.__file__)) == expected_hash, "Loaded processing module differs: " + name)
        require(cold["network_attempts"] == 14 and new_pages["network_attempts"] == 4, "Unexpected snapshot request totals")
        require(sha(live / "protocol.json") == lr["protocol_sha256"], "Live report protocol mismatch")
        validate_observation(cold, live / "http-cache", lr["cache_file_sha256"])
        validate_observation(new_pages, equal / "http-cache", er["cache_file_sha256"])
        plan = cost.build_plan(papers, config)
        require(plan == lp["plan"], "Rebuilt operation plan differs")
        require(len(cold["operations"]) == len(plan), "Historical operation length differs")
        for op, historic in zip(plan, cold["operations"], strict=True):
            require(all(historic[k] == v for k, v in op.items()), "Historical operation does not match its plan")
        costs = cost.attribute_costs(cold)
        require(costs == lr["strategy_attributed_costs"], "Historical cost attribution differs")
        hits, attempts = 0, 0
        with JsonHttpClient(live / "http-cache", max_requests=0, offline=True, retries=0) as client:
            repeated = cost.execute_plan(plan, client)
            hits += client.cache_hits; attempts += client.request_count
        for original, again in zip(cold["operations"], repeated["operations"], strict=True):
            require(again["status"] == "ok" and original["response_sha256"] == again["response_sha256"],
                    "Cached logical operation response differs")
        live_checks, live_counts = {}, {}
        for strategy in cost.STRATEGIES:
            with JsonHttpClient(live / "http-cache", max_requests=0, offline=True, retries=0) as client:
                pipeline = Pipeline(config, client, output / strategy, mode="full", strategy=strategy)
                groups = {p.paper_id: pipeline.citations(p) for p in papers}
                data = rows_data(groups)
                live_checks[strategy] = exact_data(data, read(live / f"{strategy}-citing-papers.json")["data"], strategy)
                counts = eq.summarize(groups)
                live_counts[strategy] = counts
                require(all(counts[k] == lr["normalization_from_shared_snapshot"][strategy][k] for k in counts),
                        "Live strategy counts differ")
                hits += client.cache_hits; attempts += client.request_count
        shared, page_plan = eq.load_shared(live, papers)
        require(page_plan == ep["new_operations"], "Second-page plan differs")
        shared_binding = {t: {k: {"operation_id": v["operation"]["operation_id"],
                                  "cache_file": v["cache_file"], "cache_sha256": v["cache_sha256"],
                                  "retrieved_at": v["record"]["retrieved_at"]} for k, v in g.items()}
                          for t, g in shared.items()}
        require(shared_binding == ep["shared_incoming_operations"], "Shared operation binding differs")
        require(len(new_pages["operations"]) == len(page_plan), "Second-page operation length differs")
        second_records = {}
        with JsonHttpClient(equal / "http-cache", max_requests=0, offline=True, retries=0) as client:
            for op, historic in zip(page_plan, new_pages["operations"], strict=True):
                require(all(historic[k] == v for k, v in op.items()), "Second-page history/plan differ")
                record = read(equal / "http-cache" / historic["cache_file"])
                require(client.get_json(op["url"]) == record["response"], "Second-page payload changed")
                second_records[op["target_paper_id"]] = record
            hits += client.cache_hits; attempts += client.request_count
        arms = {"single_source": {}, "multisource": {}}
        issues, page_checks = {}, []
        for paper in papers:
            t = paper.paper_id
            first, s2 = shared[t]["oa_incoming"]["record"], shared[t]["s2_incoming"]["record"]
            second = second_records[t]
            a = {"source": "openalex", "rows": first["response"]["results"], "retrieved_at": first["retrieved_at"]}
            b = {"source": "openalex", "rows": second["response"]["results"], "retrieved_at": second["retrieved_at"]}
            c = {"source": "semantic_scholar", "rows": [r.get("citingPaper") or {} for r in s2["response"]["data"]], "retrieved_at": s2["retrieved_at"]}
            for arm, gs in (("single_source", [a, b]), ("multisource", [a, c])):
                arms[arm][t], problem = eq.normalize_groups(paper, gs, config)
                issues.setdefault(arm, {})[t] = problem
            ai = [r["id"] for r in a["rows"] if r.get("id")]
            bi = [r["id"] for r in b["rows"] if r.get("id")]
            page_checks.append({"target_paper_id": t, "first_page_records": len(ai), "second_page_records": len(bi),
                "repeated_ids_between_pages": sorted(set(ai) & set(bi)),
                "duplicate_ids_within_second_page": sorted(k for k, n in Counter(bi).items() if n > 1),
                "first_reported_total": first["response"].get("meta", {}).get("count"),
                "second_reported_total": second["response"].get("meta", {}).get("count"),
                "seconds_between_retrievals": (datetime.fromisoformat(second["retrieved_at"].replace("Z", "+00:00")) - datetime.fromisoformat(first["retrieved_at"].replace("Z", "+00:00"))).total_seconds()})
        equal_checks = {arm: exact_data(rows_data(groups), read(equal / f"{arm}-citing-papers.json")["data"], arm)
                        for arm, groups in arms.items()}
        differences = {name: eq.compare_keys(arms["single_source"], arms["multisource"], field)
                       for name, field in (("all", None), ("selected", "candidate_selected"), ("deep", "selected_for_deep_read"))}
        equal_counts = {arm: eq.summarize(groups) for arm, groups in arms.items()}
        require(differences == er["key_differences"] and equal_counts == er["arms"], "Equal-budget counts/differences changed")
        require(issues == er["issues"] and page_checks == er["page_checks"], "Equal-budget issues/pages differ")
        first_seconds = sum(g["oa_incoming"]["operation"]["elapsed_seconds"] for g in shared.values())
        attributed = {"single_source": {"requests": 4 + new_pages["network_attempts"], "operation_seconds": round(first_seconds + sum(o["elapsed_seconds"] for o in new_pages["operations"]), 6)},
                      "multisource": {"requests": 8, "operation_seconds": round(first_seconds + sum(g["s2_incoming"]["operation"]["elapsed_seconds"] for g in shared.values()), 6)}}
        for arm, values in attributed.items():
            require(values["requests"] == er[f"{arm}_attributed_requests"] and values["operation_seconds"] == er[f"{arm}_attributed_operation_seconds"], "Equal-budget historical costs differ")
        require(attempts == guard["blocked_network_attempts"] == 0, "Offline replay attempted network access")
        # Reject any concurrent modification rather than producing a mixed snapshot.
        require(all(sha(local(root, p)) == h for p, h in inputs.items()), "Input changed during replay")
        result = {"schema_version": "0.1", "artifact_type": "member_a_offline_experiment_replay", "created_at": timestamp,
            "status": "verified", "trust_anchor_sha256": ANCHOR_SHA256,
            "replay_script_sha256": sha(Path(__file__)),
            "offline_processing": {"network_attempts": 0, "blocked_network_attempts": 0, "cache_hits": hits,
                "duration_seconds": round(time.perf_counter() - started, 6), "environment_file_loaded": False,
                "ambient_credentials_and_proxies_removed": True, "socket_and_dns_blocked": True},
            "historical_live_observations": {"original_collection_requests": cold["network_attempts"],
                "additional_page_requests": new_pages["network_attempts"], "total_unique_requests": cold["network_attempts"] + new_pages["network_attempts"],
                "original_collection_wall_seconds": cold["elapsed_seconds"], "additional_collection_wall_seconds": new_pages["elapsed_seconds"],
                "strategy_attributed_costs": costs, "equal_budget_attributed_costs": attributed,
                "currency_cost": None, "cost_was_remeasured": False},
            "logical_response_replays_equal": 18, "live_strategy_counts": live_counts,
            "live_strategy_exact_data_checks": live_checks, "equal_budget_counts": equal_counts,
            "equal_budget_exact_data_checks": equal_checks, "equal_budget_key_differences": differences,
            "equal_budget_page_checks_equal": True, "equal_budget_issues_equal": True,
            "source_files_unchanged": True, "quality_metrics_computed": False,
            "limitations": ["Historical request counts/time are recomputed from frozen logs, not observed again online.",
                "The trust anchor identifies published bytes; it is not a third-party attestation of server truth.",
                "The v1 replay requires its historical successful operations; errors are rejected, never invented as successful responses.",
                "Exact relation keys may include cross-arm aliases; no semantic or human-quality inference is made.",
                "Input hash checks concern experiment dependencies only; later document edits are allowed."]}
        output.mkdir(parents=True, exist_ok=False)
        for name, value in (("replay.json", result), ("input-manifest.json", {"trust_anchor": ANCHOR, "files_sha256": inputs})):
            (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Source archive/repository root; .git is not needed")
    parser.add_argument("--output", type=Path, required=True, help="New directory for compact replay proof")
    args = parser.parse_args(argv)
    try:
        result = replay(args.root.resolve(), args.output.resolve())
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
        print(f"Offline replay failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"status": result["status"], "network_attempts": 0,
                      "live_strategy_counts": result["live_strategy_counts"], "equal_budget_counts": result["equal_budget_counts"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
