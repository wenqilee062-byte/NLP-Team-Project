"""Bounded publisher metadata checks; outputs sidecars, never edits delivery data."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scholar_a.cli import load_env_file
from scholar_a.http import JsonHttpClient, SourceError
from scholar_a.sources import OpenAlexSource


def clean(value):
    return html.unescape(re.sub(r"<[^>]+>", " ", value or "")).strip()


def name_key(value):
    return re.sub(r"[^a-z]", "", value.lower())


def is_target(author):
    full = " ".join([author.get("given", ""), author.get("family", "")])
    return name_key(full) in {"luchen", "chenlu"} or name_key(author.get("name", "")) in {"luchen", "chenlu"}


def publisher_assessment(raw, requested_doi):
    """Exact DOI and named-author checks; same name alone never verifies identity."""
    message = raw.get("message", {})
    if str(message.get("DOI", "")).casefold() != requested_doi.casefold():
        return {"status": "identifier_mismatch", "matched_authors": []}
    authors = [a for a in message.get("author", []) if is_target(a)]
    if not authors:
        return {"status": "target_name_not_listed", "matched_authors": []}
    verified = [a for a in authors if a.get("ORCID", "").rsplit("/", 1)[-1] == "0000-0001-8687-4806"]
    conflicting = [a for a in authors if a.get("ORCID") and a["ORCID"].rsplit("/", 1)[-1] != "0000-0001-8687-4806"]
    sjtu = [a for a in authors if any("shanghai jiao tong" in x.get("name", "").lower() or "上海交通" in x.get("name", "") for x in a.get("affiliation", []))]
    return {"status": "target_orcid_corroborated" if verified else "publisher_orcid_conflict" if conflicting else "target_name_sjtu_corroborated" if sjtu else "publisher_name_only",
            "matched_authors": authors, "limitation": "Name-only matches do not resolve a homonym; affiliation/ORCID are publication-specific corroboration, not a manual gold label."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/http"))
    parser.add_argument("--proxy")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output directory")
    root = Path(__file__).resolve().parents[1]
    inputs = {}
    for name in ("publication_records", "citing_papers", "scholar", "representative_papers"):
        inputs[name] = json.loads((args.source / f"{name}.json").read_text(encoding="utf-8"))
    if len({x["run_id"] for x in inputs.values()}) != 1:
        parser.error("Input run IDs differ")
    pubs = inputs["publication_records"]["data"]
    selected = [p for group in inputs["citing_papers"]["data"].values() for p in group if p["candidate_selected"]]
    missing = [p for p in selected if not p["abstract"]]
    load_env_file(root / ".env")
    args.output.mkdir(parents=True)
    started = datetime.now(UTC)
    requests, snapshots, issues = {}, {}, []
    def save(name, value):
        payload = {"schema_version": "0.1", "run_id": args.output.name, "created_at": started.isoformat(), "data": value}
        (args.output / (name + ".json")).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with JsonHttpClient(args.cache_dir, max_requests=80, max_seconds=600, retries=1, proxy=args.proxy,
                        offline=args.offline) as client:
        def get(url):
            if url in requests:
                return requests[url]
            try:
                response = client.get_json(url)
                snapshots[url] = response
                requests[url] = response
                return response
            except SourceError as error:
                issues.append({"url": url, "reason": error.code})
                requests[url] = None
                return None
        def crossref(doi):
            return get("https://api.crossref.org/works/" + quote(doi, safe="/"))
        def datacite(arxiv):
            return get("https://api.datacite.org/dois/" + quote("10.48550/arXiv." + arxiv, safe="/"))
        # Reading gaps and suspicious granularity get the shared budget first.
        gap_results = []
        for p in missing:
            ids = p["external_ids"]
            cr = crossref(ids["doi"]) if ids.get("doi") else None
            abstract, source, version = None, None, None
            if cr and cr.get("message", {}).get("DOI", "").casefold() == ids.get("doi", "").casefold():
                abstract = clean(cr["message"].get("abstract")) or None
                if abstract:
                    source, version = "https://api.crossref.org/works/" + ids["doi"], "publisher_metadata"
            dc = datacite(ids["arxiv"]) if ids.get("arxiv") else None
            if not abstract and dc:
                a = dc.get("data", {}).get("attributes", {})
                if a.get("doi", "").casefold() == ("10.48550/arxiv." + ids["arxiv"]).casefold():
                    abstract = next((clean(x["description"]) for x in a.get("descriptions", []) if x.get("descriptionType", "").lower() == "abstract"), None)
                    if abstract:
                        source, version = "https://api.datacite.org/dois/10.48550/arXiv." + ids["arxiv"], "arxiv_datacite_record_version_unspecified"
            gap_results.append({"target_paper_id": p["target_paper_id"], "citing_id": p["citing_id"], "title": p["title"],
                                "abstract": abstract, "source_url": source, "source_version": version,
                                "status": "source_abstract_available" if abstract else "still_missing",
                                "limitation": "Source metadata abstract; not a citation passage. Exact arXiv revision not asserted. Frozen delivery record is unchanged."})
        crossref("10.32473/flairs.36")
        oa = OpenAlexSource(client, os.environ.get("OPENALEX_API_KEY") or None)
        identifiers = list(dict.fromkeys(p["external_ids"].get("openalex") or p["external_ids"].get("doi") or
                                        p["external_ids"].get("arxiv_doi") or "10.48550/arxiv." + p["external_ids"]["arxiv"]
                                        for p in selected + pubs if any(p["external_ids"].get(k) for k in ("openalex", "doi", "arxiv_doi", "arxiv"))))
        try:
            oa_batch = oa.batch_works(identifiers)
        except SourceError as error:
            oa_batch = {"results": [], "complete": False, "reason": error.code}
        save("openalex_batch", oa_batch)
        publication_checks = []
        for p in pubs:
            ids = p["external_ids"]
            doi = ids.get("doi") or ("10.18653/v1/" + ids["acl"] if ids.get("acl") else None)
            cr = crossref(doi) if doi else None
            check = publisher_assessment(cr, doi) if cr else {"status": "publisher_unavailable", "matched_authors": []}
            dc = datacite(ids["arxiv"]) if ids.get("arxiv") and check["status"] not in {"target_orcid_corroborated", "target_name_sjtu_corroborated"} else None
            dc_evidence = None
            if dc:
                a = dc.get("data", {}).get("attributes", {})
                if a.get("doi", "").casefold() == ("10.48550/arxiv." + ids["arxiv"]).casefold():
                    dc_evidence = {"doi": a["doi"], "titles": a.get("titles", []),
                                   "target_named_creators": [c for c in a.get("creators", []) if is_target(c)],
                                   "limitation": "Repository-deposited author metadata; name match alone does not settle identity."}
            publication_checks.append({"paper_id": p["paper_id"], "title": p["title"], "external_ids": ids,
                                       "publisher_doi_lookup": doi, "lookup_derived_from_acl_id": bool(doi and not ids.get("doi")),
                                       "crossref_url": "https://api.crossref.org/works/" + doi if doi else None,
                                       **check, "datacite": dc_evidence, "human_reviewed": False})
        # Keep exact publisher types and titles for candidate-granularity checks.
        candidate_publisher = []
        for url, response in snapshots.items():
            if "api.crossref.org" in url:
                m = response.get("message", {})
                candidate_publisher.append({"url": url, "doi": m.get("DOI"), "title": m.get("title"), "type": m.get("type"),
                                            "ISBN": m.get("ISBN"), "container_title": m.get("container-title"), "author": m.get("author")})
        save("publication_checks", publication_checks)
        save("abstract_supplements", gap_results)
        save("publisher_records", candidate_publisher)
        save("source_snapshots", snapshots)
        save("http_events", client.events)
        save("issues", issues)
        summary = {"source_run_id": inputs["scholar"]["run_id"], "operation": "read_only_metadata_audit", "run_role": "audit",
                   "network_attempts": client.request_count, "cache_hits": client.cache_hits,
                   "max_requests": 80, "max_seconds": 600, "retries_after_initial": 1,
                   "duration_seconds": round((datetime.now(UTC) - started).total_seconds(), 3),
                   "publications_checked": len(publication_checks), "publisher_status_counts": dict(Counter(p["status"] for p in publication_checks)),
                   "abstract_gaps_checked": len(gap_results), "source_abstracts_available": sum(bool(x["abstract"]) for x in gap_results),
                   "issues": len(issues), "input_sha256": {n: hashlib.sha256((args.source / (n + ".json")).read_bytes()).hexdigest() for n in inputs},
                   "queue_modified": False, "llm_calls": 0, "paid_model_cost": 0,
                   "limitations": ["Publisher name-only matches are not confirmed target identity.", "Publication pool remains partial; these are not independent human gold labels.", "Abstract supplements do not verify full text, citation intent or author honors."]}
        save("manifest", summary)
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
