"""Compare OA first 40 vs OA first 20 + S2 first 20 at eight actual requests.

Reuses the preceding live study's eight incoming responses and only fetches four
second pages. The protocol records this sequential, shared-snapshot design.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scholar_a.cli import load_config, load_env_file
from scholar_a.http import JsonHttpClient, SourceError
from scholar_a.models import CitingPaper, Envelope, Paper
from scholar_a.normalize import note_missing, openalex_paper, publication_order, s2_paper, within_cutoff
from scholar_a.ranking import deduplicate_papers, select_candidates


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def second_page_url(first_url: str, work_id: str) -> str:
    parts = urlsplit(first_url)
    pairs = parse_qsl(parts.query)
    values = dict(pairs)
    expected = {"filter": f"cites:{work_id}", "page": "1", "per_page": "20", "sort": "cited_by_count:desc"}
    if (parts.scheme != "https" or parts.netloc != "api.openalex.org" or parts.path != "/works"
            or parts.fragment or len(pairs) != len(expected) or values != expected):
        raise ValueError("First-page URL does not exactly match the frozen top-20 incoming workload")
    values["page"] = "2"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(sorted(values.items())), ""))


def load_shared(experiment: Path, papers: list[Paper]) -> tuple[dict, list[dict]]:
    cold = json.loads((experiment / "cold-observation.json").read_text(encoding="utf-8"))
    report = json.loads((experiment / "report.json").read_text(encoding="utf-8"))
    shared, plan = {}, []
    for paper in papers:
        target = paper.paper_id
        shared[target] = {}
        for kind in ("oa_incoming", "s2_incoming"):
            ops = [o for o in cold["operations"] if o["target_paper_id"] == target and o["kind"] == kind]
            if len(ops) != 1 or ops[0]["status"] != "ok" or ops[0]["network_attempts"] != 1 or ops[0]["cache_hits"]:
                raise ValueError("Shared incoming operations must each be exactly one successful live request")
            op = ops[0]
            request_events = [e for e in op["events"] if e["event"] == "request"]
            if len(request_events) != 1:
                raise ValueError("Unexpected shared request count")
            public_url = request_events[0]["url"]
            filename = hashlib.sha256(public_url.encode()).hexdigest() + ".json"
            path = experiment / "http-cache" / filename
            if sha(path) != report["cache_file_sha256"].get(filename):
                raise ValueError("Shared response cache changed")
            record = json.loads(path.read_text(encoding="utf-8"))
            shared[target][kind] = {"operation": op, "cache_file": filename,
                                    "cache_sha256": sha(path), "record": record}
            if kind == "oa_incoming":
                plan.append({"operation_id": f"P{len(plan)+1:02d}", "target_paper_id": target,
                             "url": second_page_url(public_url, paper.external_ids["openalex"]),
                             "shared_first_page_operation_id": op["operation_id"],
                             "shared_first_page_cache_sha256": sha(path)})
    return shared, plan


def collect_pages(plan: list[dict], client: JsonHttpClient) -> tuple[list[dict], dict]:
    observations, payloads = [], {}
    started = time.perf_counter()
    for op in plan:
        tick, event_index = time.perf_counter(), len(client.events)
        attempts, hits = client.request_count, client.cache_hits
        row = {**op, "status": "ok", "error_code": None}
        try:
            key = os.getenv("OPENALEX_API_KEY")
            response = client.get_json(op["url"], headers={"Authorization": f"Bearer {key}"} if key else None)
            if not isinstance(response.get("results"), list):
                raise SourceError("Second page lacks results", code="invalid_response")
            payloads[op["target_paper_id"]] = response
            row["raw_record_count"] = len(response["results"])
            row["cache_file"] = hashlib.sha256(op["url"].encode()).hexdigest() + ".json"
        except SourceError as error:
            row.update(status="failed", error_code=error.code, raw_record_count=None, cache_file=None)
        row.update(elapsed_seconds=round(time.perf_counter() - tick, 6),
                   network_attempts=client.request_count-attempts, cache_hits=client.cache_hits-hits,
                   events=client.events[event_index:])
        observations.append(row)
        print(json.dumps({k: row[k] for k in ("operation_id", "status", "error_code", "network_attempts", "elapsed_seconds")}), flush=True)
    return observations, {"network_attempts": client.request_count, "cache_hits": client.cache_hits,
                          "elapsed_seconds": round(time.perf_counter()-started, 6), "payloads": payloads}


def normalize_groups(target: Paper, groups: list[dict], config: dict) -> tuple[list[CitingPaper], list[dict]]:
    """Apply the same incoming normalization/dedup/selection rules as Pipeline."""
    pool, issues = [], []
    for group in groups:
        source, raw_rows = group["source"], group["rows"]
        normalizer = openalex_paper if source == "openalex" else s2_paper
        stamp = datetime.fromisoformat(group["retrieved_at"].replace("Z", "+00:00"))
        for raw in raw_rows:
            try:
                paper = normalizer(raw, stamp, relation="incoming")
                if not within_cutoff(paper, config["cutoff_date"]):
                    issues.append({"reason": "after_cutoff", "paper_id": paper.paper_id})
                    continue
                if len(deduplicate_papers([target, paper])) == 1:
                    continue
                order = publication_order(paper, target)
                if order == "earlier":
                    issues.append({"reason": "citation_date_conflict", "paper_id": paper.paper_id})
                values = paper.model_dump()
                values["sources"] = [s.model_copy(update={"relation": (s.relation or "") + f"; chronological_order={order}"}) for s in paper.sources]
                pool.append(CitingPaper(**values, citing_id=paper.paper_id, target_paper_id=target.paper_id,
                            chronological_order=order, relation_status="needs_verification" if order == "earlier" else "database_confirmed",
                            discovery_methods=["openalex_incoming" if source == "openalex" else "s2_incoming"]))
            except (ValueError, TypeError, KeyError, AttributeError):
                issues.append({"reason": "invalid_metadata", "source": source})
    unique = deduplicate_papers(pool)
    for paper in unique:
        paper.chronological_order = publication_order(paper, target)
        if paper.chronological_order == "earlier":
            paper.relation_status = "needs_verification"
    deep = config["deep_read_limits"].get(target.external_ids.get("doi"), config["deep_read_limit"])
    ranked = select_candidates(unique, limit=config["candidate_limit"], deep_read_limit=deep)
    for paper in ranked:
        note_missing(paper)
    return ranked, issues


def summarize(groups: dict) -> dict:
    rows = [r for g in groups.values() for r in g]
    return {"unique_relations": len(rows), "database_confirmed": sum(r.relation_status == "database_confirmed" for r in rows),
            "candidate_selected": sum(r.candidate_selected for r in rows), "deep_read_allocated": sum(r.selected_for_deep_read for r in rows)}


def compare_keys(left: dict, right: dict, field=None) -> dict:
    a = {(t, r.paper_id) for t,g in left.items() for r in g if field is None or getattr(r,field)}
    b = {(t, r.paper_id) for t,g in right.items() for r in g if field is None or getattr(r,field)}
    return {"shared": len(a & b), "single_source_only": [list(k) for k in sorted(a-b)],
            "multisource_only": [list(k) for k in sorted(b-a)],
            "note": "exact target-paper plus citing-paper keys; unmatched aliases may still occur across arms"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shared", type=Path, default=Path("data/20261206-api-cost-experiment"))
    parser.add_argument("--source", type=Path, default=Path("data/20261206-enriched/representative_papers.json"))
    parser.add_argument("--config", type=Path, default=Path("configs/chen_lu.toml"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--proxy")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Choose a new output directory")
    config = load_config(args.config)
    papers = Envelope[list[Paper]].model_validate_json(args.source.read_bytes()).data
    if len(papers) != 4 or config["candidate_limit"] != 20:
        parser.error("Exactly four targets and top-20 final selection required")
    shared_protocol = json.loads((args.shared / "protocol.json").read_text(encoding="utf-8"))
    if sha(args.source) != shared_protocol["source_sha256"] or sha(args.config) != shared_protocol["config_sha256"]:
        parser.error("Source/config differ from original live experiment")
    shared, plan = load_shared(args.shared, papers)
    args.output.mkdir(parents=True, exist_ok=False)
    protocol = {"artifact_type": "equal_actual_request_budget_experiment", "run_role": "experiment",
                "created_at": datetime.now(UTC).isoformat(), "script_sha256": sha(Path(__file__)),
                "shared_protocol_sha256": sha(args.shared / "protocol.json"), "source_sha256": sha(args.source),
                "config_sha256": sha(args.config), "cutoff_date": config["cutoff_date"],
                "arms": {"single_source": "OA page1 top20 + OA page2 next20 per target",
                         "multisource": "OA page1 top20 + S2 page1 top20 per target"},
                "shared_incoming_operations": {t:{k:{"operation_id":v["operation"]["operation_id"],
                    "cache_file":v["cache_file"],"cache_sha256":v["cache_sha256"],
                    "retrieved_at":v["record"]["retrieved_at"]} for k,v in g.items()} for t,g in shared.items()},
                "new_operations": plan, "new_budget": {"max_network_attempts":4,"max_seconds":120,"retries":0,"timeout_seconds":20},
                "limitation": "second pages acquired later than shared first pages; equal request counts, unequal API work/bytes and no randomized acquisition",
                "currency_cost": None, "llm_calls": 0}
    save(args.output / "protocol.json", protocol)
    load_env_file(Path(__file__).resolve().parents[1] / ".env")
    cache = args.output / "http-cache"
    with JsonHttpClient(cache,max_requests=4,max_seconds=120,timeout=20,retries=0,proxy=args.proxy) as client:
        observation, totals = collect_pages(plan,client)
    save(args.output / "new-page-observations.json", {"operations":observation, **{k:v for k,v in totals.items() if k!="payloads"}})
    arms = {"single_source":{},"multisource":{}}
    issues, page_checks = {}, []
    for paper in papers:
        target = paper.paper_id
        first = shared[target]["oa_incoming"]["record"]
        s2 = shared[target]["s2_incoming"]["record"]
        oa_group = {"source":"openalex","rows":first["response"]["results"],"retrieved_at":first["retrieved_at"]}
        s2_group = {"source":"semantic_scholar","rows":[r.get("citingPaper") or {} for r in s2["response"]["data"]],"retrieved_at":s2["retrieved_at"]}
        second = totals["payloads"].get(target)
        second_groups = []
        op = next(o for o in observation if o["target_paper_id"]==target)
        if second is not None:
            record = json.loads((cache/op["cache_file"]).read_text(encoding="utf-8"))
            second_groups = [{"source":"openalex","rows":second["results"],"retrieved_at":record["retrieved_at"]}]
            a = [r.get("id") for r in first["response"]["results"] if r.get("id")]
            b = [r.get("id") for r in second["results"] if r.get("id")]
            page_checks.append({"target_paper_id":target,"first_page_records":len(a),"second_page_records":len(b),
                "repeated_ids_between_pages":sorted(set(a)&set(b)),"duplicate_ids_within_second_page":sorted(k for k,n in Counter(b).items() if n>1),
                "first_reported_total":first["response"].get("meta",{}).get("count"),
                "second_reported_total":second.get("meta",{}).get("count"),
                "seconds_between_retrievals":(datetime.fromisoformat(record["retrieved_at"].replace("Z","+00:00"))-datetime.fromisoformat(first["retrieved_at"].replace("Z","+00:00"))).total_seconds()})
        for label, groups in (("single_source",[oa_group,*second_groups]),("multisource",[oa_group,s2_group])):
            rows, target_issues = normalize_groups(paper,groups,config)
            arms[label][target] = rows
            issues.setdefault(label,{})[target] = target_issues
    for label,groups in arms.items():
        save(args.output/f"{label}-citing-papers.json",{"run_role":"experiment","data":{t:[r.model_dump(mode="json") for r in g] for t,g in groups.items()}})
    # Reused multi arm must agree with the original same-snapshot pipeline.
    original = json.loads((args.shared/"multisource-citing-papers.json").read_text(encoding="utf-8"))["data"]
    semantic_keys = lambda values:{(t,r["paper_id"],r["relation_status"],r["candidate_selected"],r["selected_for_deep_read"]) for t,g in values.items() for r in g}
    equivalent = semantic_keys(original)==semantic_keys({t:[r.model_dump() for r in g] for t,g in arms["multisource"].items()})
    if not equivalent:
        raise ValueError("Shared multisource arm differs from the existing pipeline result")
    first_cost=sum(g["oa_incoming"]["operation"]["elapsed_seconds"] for g in shared.values())
    multi_cost=first_cost+sum(g["s2_incoming"]["operation"]["elapsed_seconds"] for g in shared.values())
    report={"actual_new_network_attempts":totals["network_attempts"], "actual_combined_unique_requests_including_original_14":14+totals["network_attempts"],
            "single_source_attributed_requests":4+totals["network_attempts"],"multisource_attributed_requests":8,
            "request_budget_exactly_matched":4+totals["network_attempts"]==8,
            "all_new_pages_successful":all(o["status"]=="ok" for o in observation),
            "single_source_attributed_operation_seconds":round(first_cost+sum(o["elapsed_seconds"] for o in observation),6),
            "multisource_attributed_operation_seconds":round(multi_cost,6),
            "time_definition":"sum of sequential shared-operation observations, not standalone arm end-to-end runtime",
            "arms":{label:summarize(groups) for label,groups in arms.items()},"page_checks":page_checks,"issues":issues,
            "shared_multisource_matches_original_pipeline":equivalent,
            "key_differences":{name:compare_keys(arms["single_source"],arms["multisource"],field) for name,field in (("all",None),("selected","candidate_selected"),("deep","selected_for_deep_read"))},
            "cache_file_sha256":{p.name:sha(p) for p in sorted(cache.glob("*.json"))},
            "limitations":["Equal requests do not equal latency, response bytes, service computation, monetary cost or quality.",
                           "Different-source orderings and sequential acquisition; no full-web recall claim.",
                           "Failed second pages mean incomplete single-source evidence, never true zero citations.",
                           "Formal handoff and annotation labels remain unchanged; counts are metadata only."]}
    save(args.output/"report.json",report)
    print(json.dumps({"finished":True,"new_requests":totals["network_attempts"],"matched":report["request_budget_exactly_matched"],"arms":report["arms"]}),flush=True)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
