"""Bounded supplementary locators and abstract checks; never rewrite core data.

Reuses primary Crossref/DataCite records for nine proposals. Five exact public
API operations inspect two missing abstracts and one related preprint lead.
Offline mode reads successful caches, with failures explicitly remaining misses.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scholar_a.cli import load_env_file
from scholar_a.http import JsonHttpClient, SourceError

INPUTS = ["data/20261206-metadata-continuation/identifier_proposals.json",
          "data/20261206-metadata-continuation/source_snapshots.json",
          "data/20261206-prehandoff-metadata/source_snapshots.json",
          "data/20261206-enriched/publication_records.json",
          "data/20261206-enriched/citing_papers.json"]
GAPS = ("10.1016/j.autcon.2026.107064", "10.1016/j.knosys.2024.112754")
PREPRINT_DOI = "10.2139/ssrn.5781602"


def key(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def doi_key(value: str) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", value.strip(), flags=re.I).casefold()


def author_names(authors: list[dict], source: str) -> list[str]:
    if source == "datacite":
        return [(a.get("givenName", "") + " " + a.get("familyName", "")).strip() or a.get("name", "") for a in authors]
    if source == "crossref":
        return [(a.get("given", "") + " " + a.get("family", "")).strip() for a in authors]
    return [a.get("name", "") for a in authors]


def assess_locator(proposal: dict, original: dict, publisher: dict, repository: dict) -> dict:
    """A metadata-supported navigation pointer is not identity/version gold."""
    doi = proposal["proposed_doi"]
    arxiv = original["external_ids"].get("arxiv")
    c = publisher.get("message", {})
    d = repository.get("data", {}).get("attributes", {})
    cn = author_names(c.get("author", []), "crossref")
    dn = author_names(d.get("creators", []), "datacite")
    old = author_names(original.get("authors", []), "original")
    titles_match = (any(key(t) == key(proposal["title"]) for t in c.get("title", []))
                    and any(key(t.get("title", "")) == key(proposal["title"]) for t in d.get("titles", [])))
    ids_match = (doi_key(c.get("DOI", "")) == doi
                 and arxiv and doi_key(d.get("doi", "")) == "10.48550/arxiv." + arxiv.casefold())
    ordered_authors_match = bool(cn) and all(key(n) for n in cn) and len(cn) == len(dn) and [key(n) for n in cn] == [key(n) for n in dn]
    accepted = bool(ids_match and titles_match and ordered_authors_match)
    reasons = []
    if not ids_match: reasons.append("identifier_mismatch_or_missing")
    if not titles_match: reasons.append("title_mismatch_or_missing")
    if not ordered_authors_match: reasons.append("complete_author_sequence_mismatch_or_missing")
    original_disagrees = [key(n) for n in old] != [key(n) for n in cn]
    return {"paper_id": proposal["paper_id"], "title": proposal["title"], "proposed_doi": doi,
            "status": "accepted_locator" if accepted else "candidate_unresolved",
            "locator_url": "https://doi.org/" + doi if accepted else None,
            "arxiv": arxiv, "original_id_changed": False, "human_reviewed": False,
            "title_match": titles_match, "complete_author_sequence_match": ordered_authors_match,
            "original_author_names": old, "publisher_author_names": cn, "repository_author_names": dn,
            "original_author_name_disagreement": original_disagrees,
            "publisher_type": c.get("type"), "publisher_published": c.get("published"),
            "repository_publication_year": d.get("publicationYear"),
            "publisher_relations": c.get("relation", {}), "repository_related_identifiers": d.get("relatedIdentifiers", []),
            "version_equivalence": "not_asserted", "target_scholar_identity": "not_independently_verified",
            "reasons": reasons or ["same normalized title and full ordered author list in two primary metadata records"],
            "scope": "additional work locator only; no canonical merge, authorship certification or citation judgment",
            "stop_reason": "finite proposal evidence checked; version/fulltext and independent authorship remain out of this locator task"}


def assess_abstract(payload: dict, source: str, doi: str, title: str) -> dict:
    if source == "openalex":
        observed_doi, observed_title = payload.get("doi", ""), payload.get("title", "")
        inv = payload.get("abstract_inverted_index")
        words = sorted((i, w) for w, indexes in (inv or {}).items() for i in indexes)
        abstract = " ".join(w for _, w in words) if words else None
    elif source == "semantic_scholar":
        observed_doi = (payload.get("externalIds") or {}).get("DOI", "")
        observed_title, abstract = payload.get("title", ""), payload.get("abstract")
    else:
        item = payload.get("message", {})
        observed_doi = item.get("DOI", "")
        observed_title = (item.get("title") or [""])[0]
        abstract = item.get("abstract")
    matched = doi_key(observed_doi or "") == doi and key(observed_title or "") == key(title)
    return {"status": "available" if matched and abstract else "field_missing" if matched else "record_mismatch",
            "doi_and_title_match": matched, "abstract": abstract if matched and abstract else None,
            "character_count": len(abstract) if matched and abstract else 0}


def save(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")


def run(output: Path, cache: Path, *, offline=False, proxy=None, root: Path = ROOT) -> dict:
    if output.exists(): raise ValueError("Choose a new output directory")
    if offline:
        frozen = json.loads((cache.parent / "protocol.json").read_bytes())
        for p, digest in frozen["input_sha256"].items():
            if p not in INPUTS or hashlib.sha256((root/p).read_bytes()).hexdigest() != digest:
                raise ValueError("Frozen input changed")
        if set(frozen["input_sha256"]) != set(INPUTS): raise ValueError("Frozen input set differs")
        hashes = json.loads((cache.parent / "cache_hashes.json").read_bytes())
        for name, digest in hashes.items():
            if Path(name).name != name or hashlib.sha256((cache/name).read_bytes()).hexdigest() != digest:
                raise ValueError("Frozen cache changed")
    docs = {p: json.loads((root / p).read_bytes()) for p in INPUTS}
    proposals = [p for p in docs[INPUTS[0]]["data"] if p.get("proposed_doi")]
    pubs = {p["paper_id"]: p for p in docs[INPUTS[3]]["data"]}
    prior = docs[INPUTS[2]]["data"]
    continuation = docs[INPUTS[1]]["data"]
    gaps = {p["paper_id"].removeprefix("doi:"): {**p, "target_paper_id": target}
            for target, rows in docs[INPUTS[4]]["data"].items() for p in rows if p["paper_id"].removeprefix("doi:") in GAPS}
    if len(proposals) != 9 or len(gaps) != 2: raise ValueError("Frozen scope must be nine proposals and two abstract gaps")
    locators = []
    for proposal in proposals:
        original = pubs[proposal["paper_id"]]
        cr_url = proposal["source_url"]
        dc_url = "https://api.datacite.org/dois/10.48550/arXiv." + original["external_ids"]["arxiv"]
        result = assess_locator(proposal, original, continuation[cr_url], prior[dc_url])
        result["primary_evidence"] = [{"file": INPUTS[1], "json_pointer": "/data/" + cr_url.replace("~", "~0").replace("/", "~1"), "url": cr_url},
                                      {"file": INPUTS[2], "json_pointer": "/data/" + dc_url.replace("~", "~0").replace("/", "~1"), "url": dc_url}]
        locators.append(result)
    fields = "title,abstract,externalIds,authors,year,openAccessPdf"
    plan = []
    for doi in GAPS:
        plan.extend([{"source": "openalex", "doi": doi, "url": "https://api.openalex.org/works/https://doi.org/" + doi},
                     {"source": "semantic_scholar", "doi": doi, "url": "https://api.semanticscholar.org/graph/v1/paper/DOI:" + doi + "?fields=" + fields}])
    plan.insert(2, {"source": "crossref", "doi": PREPRINT_DOI, "url": "https://api.crossref.org/works/" + PREPRINT_DOI})
    output.mkdir(parents=True)
    protocol = {"operation": "remaining_metadata_bounded_check", "created_at": datetime.now(UTC).isoformat(),
                "source_run_id": docs[INPUTS[4]]["run_id"], "run_role": "audit", "offline": offline,
                "max_requests": 30, "max_seconds": 300, "retries": 0, "planned_operations": plan,
                "input_sha256": {p: hashlib.sha256((root/p).read_bytes()).hexdigest() for p in INPUTS},
                "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "formal_data_modified": False, "human_gold_added": 0, "llm_calls": 0}
    save(output/"protocol.json", protocol)
    if not offline: load_env_file(root / ".env")
    results, snapshots = [], {}
    with JsonHttpClient(cache, max_requests=30, max_seconds=300, retries=0, proxy=proxy, offline=offline) as client:
        for op in plan:
            start, before, hits = len(client.events), client.request_count, client.cache_hits
            headers = {}
            if not offline and op["source"] == "openalex" and os.getenv("OPENALEX_API_KEY"):
                headers["Authorization"] = "Bearer " + os.environ["OPENALEX_API_KEY"]
            if not offline and op["source"] == "semantic_scholar" and os.getenv("SEMANTIC_SCHOLAR_API_KEY"):
                headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
            item = {**op, "status": "retrieved"}
            try:
                payload = client.get_json(op["url"], headers=headers)
                snapshots[op["url"]] = payload
                title = gaps[GAPS[0]]["title"] if op["doi"] == PREPRINT_DOI else gaps[op["doi"]]["title"]
                item["abstract_check"] = assess_abstract(payload, op["source"], op["doi"], title)
            except SourceError as error:
                item.update(status="unavailable", error_code=error.code, abstract_check=None)
            item.update(network_attempts=client.request_count-before, cache_hits=client.cache_hits-hits,
                        events=client.events[start:])
            results.append(item)
            print(json.dumps({k: item[k] for k in ("source", "doi", "status", "network_attempts", "cache_hits")}))
        total_requests, total_hits = client.request_count, client.cache_hits
    abstract_rows = []
    for doi in GAPS:
        applicable = [r for r in results if r["doi"] == doi]
        found = next((r for r in applicable if (r.get("abstract_check") or {}).get("status") == "available"), None)
        old = prior["https://api.crossref.org/works/" + doi]["message"]
        abstract_rows.append({"paper_id": "doi:" + doi, "target_paper_id": gaps[doi]["target_paper_id"],
            "selected_for_deep_read": gaps[doi]["selected_for_deep_read"],
            "status": "formal_api_abstract_available" if found else "formal_api_abstract_unresolved",
            "abstract": found["abstract_check"]["abstract"] if found else None,
            "source_url": found["url"] if found else None,
            "earlier_crossref_abstract_present": bool(old.get("abstract")), "human_reviewed": False,
            "formal_data_modified": False, "stop_reason": "finite exact-DOI source plan exhausted; do not infer absent abstract or access entitlement"})
    preprint = next(r for r in results if r["doi"] == PREPRINT_DOI)
    preprint.update(relationship="related_preprint_candidate", formal_paper_id="doi:"+GAPS[0],
                    formal_abstract_replaced=False, fulltext_or_version_equivalence_verified=False,
                    limitation="Search lead has matching title and author set but different order; a preprint abstract cannot fill a formal-version field.")
    report = {"source_run_id": docs[INPUTS[4]]["run_id"], "offline": offline,
        "network_attempts": total_requests, "cache_hits": total_hits, "planned_operations": len(plan),
        "operation_status_counts": dict(Counter(r["status"] for r in results)),
        "locator_status_counts": dict(Counter(r["status"] for r in locators)),
        "original_author_name_disagreements": [r["paper_id"] for r in locators if r["original_author_name_disagreement"]],
        "new_formal_api_abstracts": sum(r["abstract"] is not None for r in abstract_rows),
        "human_gold_added": 0, "canonical_ids_changed": 0, "formal_queue_changed": False,
        "currency_cost": None, "llm_calls": 0,
        "limitations": ["Accepted locators establish matching work metadata, not exact text versions or target identity.",
          "Cached inputs retain earlier timestamps; they were not requested anew.",
          "This run uses a finite five-operation plan below the 30 request cap; unavailable sources are not retried.",
          "Offline misses are not re-executed live failures; report the original observation separately.",
          "New files are standalone supplements; the existing handoff exporter does not auto-merge them."]}
    for name, data in [("locator_supplements", locators), ("abstract_checks", abstract_rows), ("related_preprint", preprint),
                       ("operations", results), ("source_snapshots", snapshots), ("report", report)]: save(output/(name+".json"), data)
    save(output/"cache_hashes.json", {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(cache.glob("*.json"))})
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--cache-dir", type=Path)
    p.add_argument("--proxy")
    p.add_argument("--offline", action="store_true")
    a = p.parse_args(argv)
    try: result = run(a.output, a.cache_dir or a.output/"http-cache", offline=a.offline, proxy=a.proxy)
    except (ValueError, KeyError, OSError) as error:
        print("Metadata check failed: " + str(error), file=sys.stderr); return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__": raise SystemExit(main())
