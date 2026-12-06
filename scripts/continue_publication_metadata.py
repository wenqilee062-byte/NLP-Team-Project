"""Resume budget-stopped publication checks and bounded exact-title DOI discovery.

Creates append-only audit outputs. Discovery never mutates frozen paper IDs,
queues, or human labels. Uses the existing public cache without any API key.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import quote, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scholar_a.http import JsonHttpClient, SourceError
from check_publication_metadata import is_target, publisher_assessment


def title_key(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def exact_candidates(title: str, items: list[dict]) -> list[dict]:
    """Strict title + target full name gives a DOI proposal, not an identity label."""
    found = {}
    for item in items:
        doi = item.get("DOI", "")
        if (re.fullmatch(r"10\.\d{4,9}/\S+", doi, re.I)
                and any(title_key(t) == title_key(title) for t in item.get("title", []))
                and any(is_target(a) for a in item.get("author", []))):
            found[doi.casefold()] = item
    return list(found.values())


def retry_urls(issues: list[dict]) -> list[str]:
    urls = []
    for issue in issues:
        url = issue.get("url", "")
        parsed = urlsplit(url)
        if (issue.get("reason") == "request_budget_exceeded" and parsed.scheme == "https"
                and parsed.hostname in {"api.crossref.org", "api.datacite.org"}
                and not parsed.username and not parsed.query and not parsed.fragment):
            urls.append(url)
    # Publisher lookups get priority; repeated URLs consume one operation.
    return sorted(dict.fromkeys(urls), key=lambda u: ("api.crossref.org" not in u, u))


def run(source: Path, previous: Path, output: Path, client: JsonHttpClient) -> dict:
    if output.exists():
        raise ValueError("Choose a new output directory")
    created = datetime.now(UTC).isoformat()
    inputs = [source / "publication_records.json", previous / "publication_checks.json",
              previous / "issues.json", previous / "manifest.json"]
    payloads = [json.loads(p.read_text(encoding="utf-8")) for p in inputs]
    pubs = payloads[0]["data"]
    previous_checks = payloads[1]["data"]
    if (payloads[3]["data"]["source_run_id"] != payloads[0]["run_id"]
            or payloads[1]["run_id"] != payloads[3]["run_id"]
            or payloads[2]["run_id"] != payloads[3]["run_id"]):
        raise ValueError("Source and previous audit runs do not match")
    if (len({p["paper_id"] for p in pubs}) != len(pubs)
            or {p["paper_id"] for p in pubs} != {p["paper_id"] for p in previous_checks}
            or len(previous_checks) != len(pubs)):
        raise ValueError("Publication keys must match the previous audit exactly")
    checks = deepcopy(previous_checks)
    by_id = {p["paper_id"]: p for p in checks}
    requested, snapshots, issues, retries = {}, {}, [], []

    def get(url):
        if url not in requested:
            try:
                requested[url] = client.get_json(url)
                snapshots[url] = requested[url]
            except SourceError as error:
                requested[url] = None
                issues.append({"url": url, "reason": error.code})
        return requested[url]

    # The finite original failure list is carried forward, never interpreted as
    # 'no publication found'. No successful old queries are repeated.
    for url in retry_urls(payloads[2]["data"]):
        response = get(url)
        retries.append({"url": url, "status": "retrieved" if response is not None else "unavailable",
                        "reason": None if response is not None else next(x["reason"] for x in reversed(issues) if x["url"] == url)})
    for check in checks:
        url = check.get("crossref_url")
        if url in requested:
            check["previous_status"] = check["status"]
            if requested[url] is not None:
                check.update(publisher_assessment(requested[url], check["publisher_doi_lookup"]))
            check["continuation_lookup_status"] = "retrieved" if requested[url] is not None else "unavailable"
        arxiv = check["external_ids"].get("arxiv")
        dc_url = "https://api.datacite.org/dois/10.48550/arXiv." + arxiv if arxiv else None
        if dc_url in snapshots:
            attributes = snapshots[dc_url].get("data", {}).get("attributes", {})
            if attributes.get("doi", "").casefold() == ("10.48550/arxiv." + arxiv).casefold():
                check["datacite"] = {"doi": attributes["doi"], "titles": attributes.get("titles", []),
                    "target_named_creators": [a for a in attributes.get("creators", []) if is_target(a)],
                    "limitation": "Repository name-only evidence does not settle identity."}

    discoveries = []
    for p in pubs:
        old = by_id[p["paper_id"]]
        if old.get("publisher_doi_lookup"):
            continue
        proposal = {"paper_id": p["paper_id"], "title": p["title"], "human_reviewed": False,
                    "status": "pending", "proposed_doi": None, "canonical_id_changed": False}
        # Encoding-damaged titles are not repaired by guessing a different work.
        if "\ufffd" in p["title"] or len(title_key(p["title"])) < 12:
            proposal["status"] = "title_unusable_for_exact_search"
            discoveries.append(proposal)
            continue
        url = "https://api.crossref.org/works?" + urlencode({"query.title": p["title"], "rows": 3})
        proposal["search_url"] = url
        response = get(url)
        if response is None:
            proposal["status"] = "search_unavailable"
            discoveries.append(proposal)
            continue
        items = response.get("message", {}).get("items", [])
        candidates = exact_candidates(p["title"], items)
        proposal["returned_candidates"] = [{"doi": i.get("DOI"), "title": i.get("title"), "type": i.get("type")} for i in items]
        proposal["exact_title_named_author_candidates"] = len(candidates)
        if len(candidates) == 1:
            doi = candidates[0]["DOI"].casefold()
            detail_url = "https://api.crossref.org/works/" + quote(doi, safe="/")
            detail = get(detail_url)
            exact = detail and exact_candidates(p["title"], [detail.get("message", {})])
            if exact and detail["message"].get("DOI", "").casefold() == doi:
                assessment = publisher_assessment(detail, doi)
                proposal.update(status="exact_title_doi_proposal", proposed_doi=doi,
                                source_url=detail_url, publisher_assessment=assessment,
                                limitation="Exact normalized title and target name support this proposal; version equivalence and human ownership review remain pending.")
                old.update(continuation_doi_proposal=doi, continuation_doi_source=detail_url,
                           continuation_proposal_assessment=assessment)
            else:
                proposal["status"] = "detail_unavailable_or_mismatched"
        else:
            proposal["status"] = "ambiguous_exact_matches" if candidates else "no_exact_match_in_top3"
        discoveries.append(proposal)

    summary = {"source_run_id": payloads[0]["run_id"], "previous_audit_run_id": payloads[3]["run_id"],
        "operation": "bounded_metadata_continuation", "run_role": "audit", "queue_modified": False,
        "network_attempts": client.request_count, "cache_hits": client.cache_hits,
        "max_requests": client.max_requests, "max_seconds": client.max_seconds,
        "prior_budget_stopped_requests": len(retries), "retry_retrieved": sum(r["status"] == "retrieved" for r in retries),
        "publication_records": len(checks), "publisher_status_counts": dict(Counter(c["status"] for c in checks)),
        "identifier_discovery_status_counts": dict(Counter(c["status"] for c in discoveries)),
        "issues": len(issues), "human_gold_added": 0, "llm_calls": 0,
        "input_sha256": {p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
        "limitations": ["DOI discoveries are proposals, not canonical-ID migrations or independent human identity labels.",
                         "Top-three title discovery is bounded and does not establish absence or complete publication coverage.",
                         "Retained earlier metadata is not represented as freshly fetched."]}
    output.mkdir(parents=True)
    for name, value in {"manifest": summary, "publication_checks": checks, "retried_requests": retries,
            "identifier_proposals": discoveries, "source_snapshots": snapshots,
            "http_events": client.events, "issues": issues}.items():
        payload = {"schema_version": "0.1", "run_id": output.name, "created_at": created, "data": value}
        (output / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/http"))
    parser.add_argument("--proxy")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    with JsonHttpClient(args.cache_dir, max_requests=80, max_seconds=600, retries=1,
                        proxy=args.proxy, offline=args.offline) as client:
        result = run(args.source, args.previous, args.output, client)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
