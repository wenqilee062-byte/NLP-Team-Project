"""Fill metadata gaps in a frozen queue without replacing its selected relations."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from .chronology import compare_intervals, source_date_interval
from .http import JsonHttpClient
from .models import CitingPaper, Envelope, Paper, Scholar
from .normalize import note_missing, publication_order
from .pipeline import Pipeline, write_envelope


def read_envelope(path: Path, data_type):
    return Envelope[data_type].model_validate_json(path.read_text(encoding="utf-8"))


def identity_keys(paper: Paper) -> set[tuple[str, str]]:
    return {(key, paper.external_ids[key].casefold()) for key in ("doi", "arxiv", "openalex", "semantic_scholar") if paper.external_ids.get(key)}


def merge_metadata(base: CitingPaper, extra: Paper) -> tuple[CitingPaper, list[str]]:
    """Require an explicit shared identifier; stable queue IDs/flags never change."""
    if not identity_keys(base).intersection(identity_keys(extra)):
        raise ValueError("Supplement lacks an explicit shared identifier")
    if base.external_ids.get("doi") and extra.external_ids.get("doi") and base.external_ids["doi"] != extra.external_ids["doi"]:
        raise ValueError("Conflicting publisher DOIs")
    merged = base.model_copy(deep=True)
    changed = []
    for field in ("abstract", "venue", "year", "cited_by_count"):
        current, incoming = getattr(merged, field), getattr(extra, field)
        empty = current is None or (isinstance(current, str) and not current.strip())
        if empty and incoming is not None and (not isinstance(incoming, str) or incoming.strip()):
            setattr(merged, field, getattr(extra, field))
            changed.append(field)
    # A more precise date must concern the same publisher DOI and year.
    same_doi = bool(base.external_ids.get("doi") and base.external_ids.get("doi") == extra.external_ids.get("doi"))
    precision = {None: -1, "year": 0, "month": 1, "day": 2}
    if (same_doi and extra.publication_date and base.year is not None and base.year == extra.year
            and extra.publication_date[:4] == str(base.year)
            and (not base.publication_date or base.publication_date[:4] == str(base.year))
            and precision.get(extra.publication_date_precision, -1) > precision.get(base.publication_date_precision, -1)):
        merged.publication_date = extra.publication_date
        merged.publication_date_precision = extra.publication_date_precision
        changed.extend(["publication_date", "publication_date_precision"])
    new_links = [url for url in extra.full_text_candidates if url not in merged.full_text_candidates]
    if new_links:
        merged.full_text_candidates.extend(new_links)
        changed.append("full_text_candidates")
    previous_ids = dict(merged.external_ids)
    for namespace, value in extra.external_ids.items():
        merged.external_ids.setdefault(namespace, value)
    if previous_ids != merged.external_ids:
        changed.append("external_ids")
    if changed:
        known = {item.model_dump_json() for item in merged.sources}
        merged.sources.extend(item for item in extra.sources if item.model_dump_json() not in known)
    return note_missing(merged), changed


def quality_summary(groups: dict[str, list[CitingPaper]]) -> dict:
    selected = [paper for group in groups.values() for paper in group if paper.candidate_selected]
    deep = [paper for paper in selected if paper.selected_for_deep_read]
    def summarize(rows):
        return {"relations": len(rows), "missing_abstract": sum(not paper.abstract for paper in rows),
                "missing_fulltext_link": sum(not paper.full_text_candidates for paper in rows),
                "unresolved_chronology": sum(paper.chronological_order in {"unknown", "same_year_order_unknown"} for paper in rows)}
    return {"selected": summarize(selected), "deep_read": summarize(deep)}


def _lookup(paper: Paper) -> str | None:
    return paper.external_ids.get("openalex") or paper.external_ids.get("doi") or paper.external_ids.get("arxiv_doi") or (
        "10.48550/arxiv." + paper.external_ids["arxiv"] if paper.external_ids.get("arxiv") else None)


def refine_run(source_dir: Path, output_dir: Path, config: dict, client: JsonHttpClient,
               chronology_path: Path | None = None) -> dict:
    scholar = read_envelope(source_dir / "scholar.json", Scholar)
    representatives = read_envelope(source_dir / "representative_papers.json", list[Paper])
    citations = read_envelope(source_dir / "citing_papers.json", dict[str, list[CitingPaper]])
    previous_manifest = read_envelope(source_dir / "manifest.json", dict)
    if len({value.run_id for value in (scholar, representatives, citations, previous_manifest)}) != 1:
        raise ValueError("Source envelopes must have one run ID")
    if previous_manifest.data.get("run_role") == "experiment":
        raise ValueError("Refinement requires an established delivery queue, not experimental selections")
    if config["cutoff_date"] != previous_manifest.data["cutoff_date"]:
        raise ValueError("Refinement must retain the source cutoff")
    carried = {}
    for name in ("coverage", "publication_records", "review_queue"):
        path = source_dir / f"{name}.json"
        if path.exists():
            envelope = read_envelope(path, object)
            if envelope.run_id != scholar.run_id:
                raise ValueError("Auxiliary source files must have the same run ID")
            carried[name] = envelope.data
    pipe = Pipeline(config, client, output_dir)
    before = quality_summary(citations.data)
    wanted = [paper for group in citations.data.values() for paper in group if paper.candidate_selected and (
        not paper.abstract or not paper.full_text_candidates or paper.chronological_order in {"unknown", "same_year_order_unknown"})]
    # Read-priority records determine request order if the shared budget ends.
    wanted.sort(key=lambda paper: not paper.selected_for_deep_read)
    lookups = list(dict.fromkeys(value for paper in wanted if (value := _lookup(paper))))
    output_dir.mkdir(parents=True, exist_ok=False)
    operation = "enrich_openalex_batch"
    response = pipe.call(operation, lambda: pipe.oa.batch_works(lookups), reason="Fill selected queue metadata gaps, prioritizing the 30 allocated reading relations")
    extras = [paper for raw in (response or {}).get("results", []) if (paper := pipe.normalize(raw, "openalex", operation))]
    if response and not response.get("complete"):
        pipe.issues.append({"reason": "batch_incomplete", "missing": response.get("missing", []), "failures": response.get("failures", [])})
    changes, chronologies = [], []
    targets = {paper.paper_id: paper for paper in representatives.data}
    for target_id, group in citations.data.items():
        for index, paper in enumerate(group):
            if not paper.candidate_selected:
                continue
            matches = [extra for extra in extras if identity_keys(paper).intersection(identity_keys(extra))]
            if not matches:
                continue
            for extra in matches:
                try:
                    updated, changed = merge_metadata(paper, extra)
                except ValueError:
                    pipe.issues.append({"reason": "supplement_identity_conflict", "citing_id": paper.citing_id, "target": target_id})
                    continue
                order = publication_order(updated, targets[target_id])
                if paper.chronological_order in {"unknown", "same_year_order_unknown"} and order in {"later", "same_or_later"}:
                    updated.chronological_order = order
                    changed.append("chronological_order")
                if order == "earlier" and paper.chronological_order != "earlier":
                    pipe.issues.append({"reason": "new_chronology_conflict", "citing_id": paper.citing_id, "target": target_id,
                                        "action": "Do not silently replace the assigned queue; B must review this relation"})
                if changed:
                    changes.append({"target_paper_id": target_id, "citing_id": paper.citing_id, "changed_fields": changed,
                                    "before": {field: getattr(paper, field) for field in changed},
                                    "after": {field: getattr(updated, field) for field in changed},
                                    "source": [item.model_dump(mode="json") for item in extra.sources]})
                group[index] = paper = updated
    # A publisher record may lack an abstract while its explicitly linked arXiv
    # version has one. One bounded batch is allowed; no title-based association.
    preprints = list(dict.fromkeys(
        "10.48550/arxiv." + paper.external_ids["arxiv"]
        for group in citations.data.values() for paper in group
        if paper.candidate_selected and not paper.abstract and paper.external_ids.get("arxiv")
        and "10.48550/arxiv." + paper.external_ids["arxiv"] not in lookups
    ))
    if preprints:
        operation = "enrich_openalex_preprint_batch"
        response = pipe.call(operation, lambda: pipe.oa.batch_works(preprints),
                             reason="Fill remaining abstracts from explicitly linked arXiv versions; keep publisher dates and queue IDs")
        extras = [paper for raw in (response or {}).get("results", [])
                  if (paper := pipe.normalize(raw, "openalex", operation))
                  and paper.external_ids.get("arxiv_doi") and not paper.external_ids.get("doi")]
        if response and not response.get("complete"):
            pipe.issues.append({"reason": "preprint_batch_incomplete", "missing": response.get("missing", []),
                                "failures": response.get("failures", [])})
        for target_id, group in citations.data.items():
            for index, paper in enumerate(group):
                if not paper.candidate_selected or paper.abstract or not paper.external_ids.get("arxiv"):
                    continue
                extra = next((item for item in extras if item.abstract
                              and item.external_ids.get("arxiv") == paper.external_ids["arxiv"]), None)
                if extra is None:
                    continue
                # Only copy the version-labelled abstract and its provenance.
                # Its venue/date/citation count describe a different version.
                updated = paper.model_copy(deep=True)
                updated.abstract = extra.abstract
                for provenance in extra.sources:
                    provenance.relation = "preprint_abstract_supplement"
                updated.sources.extend(extra.sources)
                group[index] = note_missing(updated)
                changes.append({"target_paper_id": target_id, "citing_id": paper.citing_id,
                                "changed_fields": ["abstract"], "before": {"abstract": paper.abstract},
                                "after": {"abstract": updated.abstract}, "source_version": "arxiv_preprint",
                                "source": [item.model_dump(mode="json") for item in extra.sources],
                                "limitation": "Preprint abstract; equivalence to final publisher wording is not verified."})
    if chronology_path:
        evidence = json.loads(chronology_path.read_text(encoding="utf-8"))
        for review in evidence.get("reviews", []):
            target_id, citing_id = review["target_paper_id"], review["citing_id"]
            group = citations.data.get(target_id, [])
            paper = next((item for item in group if item.citing_id == citing_id), None)
            if paper is None:
                pipe.issues.append({"reason": "chronology_review_missing_relation", "target": target_id, "citing_id": citing_id})
                continue
            comparisons = []
            for pair in review["version_pairs"]:
                def interval(role):
                    item = pair[role]
                    return source_date_interval(item["date"], source=item["source"], version=pair["version"], precision=item["precision"])
                comparisons.append(compare_intervals(interval("citing"), interval("target")))
            old_order = paper.chronological_order
            applied = bool(comparisons and all(item["status"] == "later" for item in comparisons)
                           and old_order in {"unknown", "same_year_order_unknown"})
            if applied:
                paper.chronological_order = "later"
            chronologies.append({**review, "comparisons": comparisons, "previous_order": old_order,
                                 "applied": applied, "new_order": paper.chronological_order,
                                 "limitation": "Version-specific time order only; not citation-intent or full-text verification."})
        pipe.raw["curated_chronology"] = {"verification_method": "AI-assisted reading of linked primary-source metadata; not an automated API response", "evidence": evidence}
    after = quality_summary(citations.data)
    for group in citations.data.values():
        for paper in group:
            note_missing(paper)
    old_rows = read_envelope(source_dir / "citing_papers.json", dict[str, list[CitingPaper]]).data
    queue = lambda groups: [(target, p.paper_id, p.citing_id, p.candidate_selected, p.selected_for_deep_read)
                           for target, group in groups.items() for p in group]
    if queue(old_rows) != queue(citations.data):
        raise ValueError("Refinement changed queue identity/order/selection")
    # All carried-forward files get the new envelope; lineage retains the parent.
    outputs = {"scholar": scholar.data, "representative_papers": representatives.data, "citing_papers": citations.data,
               "metadata_changes": changes, "chronology_reviews": chronologies,
               "retrieval_log": pipe.operations, "source_snapshots": pipe.raw, "http_events": client.events,
               "quality": {"before": before, "after": after, "queue_preserved": True}, "run_config": config}
    outputs.update(carried)
    previous_issues = outputs.pop("review_queue", [])
    outputs["review_queue"] = [{"reason": "carried_forward_source_issues", "source_run_id": scholar.run_id,
                                "note": "Historical issues retained; chronology_reviews and metadata_changes record any resolution.", "issues": previous_issues}, *pipe.issues]
    coverage = outputs.get("coverage", {})
    for target_id, group in citations.data.items():
        if target_id in coverage:
            coverage[target_id]["chronology_unresolved"] = sum(p.chronological_order in {"unknown", "same_year_order_unknown"} for p in group)
    outputs["lineage"] = {"source_run_id": scholar.run_id, "source_directory": source_dir.as_posix(),
                          "input_sha256": {name: hashlib.sha256((source_dir / name).read_bytes()).hexdigest()
                                           for name in ("scholar.json", "representative_papers.json", "citing_papers.json", "manifest.json")}}
    manifest = {**previous_manifest.data, "source_run_id": scholar.run_id, "run_role": "delivery", "operation": "metadata_refinement",
                "queue_policy": "Preserved parent IDs, ordering and 80/30 flags; no new reading allocation.",
                "offline": getattr(client, "offline", False), "network_attempts": client.request_count, "cache_hits": client.cache_hits,
                "request_budget": config["max_requests"], "time_budget_seconds": config["max_seconds"],
                "duration_seconds": round((datetime.now(UTC) - pipe.started).total_seconds(), 3),
                "metadata_changes": len(changes), "issues": len(pipe.issues), "llm_calls": 0, "paid_model_cost": 0,
                "status": "needs_review" if any(item["reason"] == "new_chronology_conflict" for item in pipe.issues) else previous_manifest.data["status"]}
    outputs["manifest"] = manifest
    for name, data in outputs.items():
        write_envelope(output_dir / f"{name}.json", data, pipe.run_id, pipe.started)
    return manifest
