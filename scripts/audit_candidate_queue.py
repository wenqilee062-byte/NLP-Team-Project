"""Offline, non-mutating audit and pending-reference preparation for member A.

Only explicitly saved run files and their parent source snapshots are read.
No HTTP client, environment loader, reranker or semantic classifier is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scholar_a.models import CitingPaper, Envelope, Paper, Scholar  # noqa: E402


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _pointer(value: str) -> str:
    return str(value).replace("~", "~0").replace("/", "~1")


def _title(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def identifier_aliases(record: dict) -> set[str]:
    """Normalize explicit work IDs only; titles/authors never establish identity."""
    values = dict(record.get("external_ids") or {})
    for field in ("paper_id", "citing_id"):
        value = record.get(field, "")
        if ":" in value:
            namespace, identifier = value.split(":", 1)
            values[f"{namespace}_alias_{field}"] = identifier
    result = set()
    for namespace, value in values.items():
        namespace = re.sub(r"_alias_.*$", "", namespace.casefold())
        value = str(value).strip()
        if namespace in {"paper_id", "citing_id"} and ":" in value:
            namespace, value = value.split(":", 1)
        if namespace in {"doi", "arxiv_doi"}:
            value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", value, flags=re.I).casefold()
            if value.startswith("10.48550/arxiv."):
                namespace, value = "arxiv", value.split("arxiv.", 1)[1]
            else:
                namespace = "doi"
        if namespace == "arxiv":
            value = re.sub(r"^https?://arxiv\.org/(?:abs|pdf)/", "", value, flags=re.I)
            value = re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", value, flags=re.I).casefold()
        if namespace == "openalex":
            value = value.rsplit("/", 1)[-1].upper()
        if namespace == "semantic_scholar":
            value = value.casefold()
        if namespace in {"doi", "arxiv", "openalex", "semantic_scholar", "corpusid", "pubmed", "pubmedcentral", "dblp", "acl"} and value:
            result.add(f"{namespace}:{value}")
    return result


def _source_record(raw: dict) -> tuple[str, dict, list[tuple[str, Any]], str] | None:
    if str(raw.get("id", "")).startswith("https://openalex.org/W") and (raw.get("title") or raw.get("display_name")):
        ids = {"openalex": raw["id"], "doi": raw.get("doi") or ""}
        ids.update({key: value for key, value in (raw.get("ids") or {}).items() if key in {"doi", "arxiv", "openalex"} and value})
        fields = [(key, raw[key]) for key in ("type", "type_crossref") if raw.get(key)]
        return "openalex", ids, fields, raw.get("title") or raw["display_name"]
    if raw.get("paperId") and raw.get("title"):
        ids = {"semantic_scholar": raw["paperId"]}
        ids.update({{"DOI": "doi", "ArXiv": "arxiv", "CorpusId": "corpusid"}.get(key, key.lower()): value
                    for key, value in (raw.get("externalIds") or {}).items() if value})
        fields = [("publicationTypes", raw["publicationTypes"])] if raw.get("publicationTypes") else []
        return "semantic_scholar", ids, fields, raw["title"]
    if raw.get("DOI") and (raw.get("type") or raw.get("title")):
        titles = raw.get("title") or []
        title = (titles[0] if titles else "") if isinstance(titles, list) else titles
        return "crossref", {"doi": raw["DOI"]}, [("type", raw["type"])] if raw.get("type") else [], title
    return None


def _walk(value: Any, pointer: str):
    if isinstance(value, dict):
        yield value, pointer
        for key, child in value.items():
            yield from _walk(child, f"{pointer}/{_pointer(key)}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{pointer}/{index}")


def _index_snapshots(paths: list[Path]) -> tuple[dict, list[dict]]:
    index, operations = defaultdict(list), []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))["data"]
        entries = [(None, data)] if path.name == "openalex_batch.json" else data.items()
        for key, snapshot in entries:
            if not isinstance(snapshot, dict):
                continue
            operation = snapshot.get("operation") or {}
            if not isinstance(operation, dict):
                continue
            base = "/data" if key is None else f"/data/{_pointer(key)}"
            operations.append({"file": _path(path), "json_pointer": base, "operation": operation.get("operation"),
                               "target": operation.get("target")})
            wrapped = "response" in snapshot
            for raw, pointer in _walk(snapshot.get("response") if wrapped else snapshot, base + "/response" if wrapped else base):
                source = _source_record(raw)
                if source is None:
                    continue
                name, identifiers, types, title = source
                aliases = identifier_aliases({"external_ids": identifiers})
                observation = {
                    "source": name, "file": _path(path), "json_pointer": pointer,
                    "source_url": key if isinstance(key, str) and key.startswith("https://") else None,
                    "operation": operation.get("operation"), "operation_target": operation.get("target"),
                    "title": title, "aliases": sorted(aliases),
                    "work_type_fields": [{"field": field, "value": value} for field, value in types],
                    "publication_date": raw.get("publication_date"),
                    "publication_date_precision": raw.get("publication_date_precision"),
                }
                for alias in aliases:
                    index[alias].append(observation)
    return index, operations


def link_kind(url: str) -> str:
    """Describe URL syntax only: none of these categories asserts accessibility."""
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        return "invalid_http_url"
    path = parsed.path.casefold()
    if path.endswith(".pdf") or re.search(r"/pdf(?:/|$)", path):
        return "pdf_path_hint"
    if "/download/" in path or path.endswith(("/download", "/document")):
        return "download_endpoint_hint"
    return "landing_or_other_url"


def _groups(records: list[dict]) -> list[dict]:
    parents = list(range(len(records)))
    def find(index):
        while parents[index] != index:
            index = parents[index]
        return index
    aliases = {}
    for index, record in enumerate(records):
        for alias in record["identifier_aliases"]:
            if alias in aliases:
                parents[find(index)] = find(aliases[alias])
            else:
                aliases[alias] = index
    groups = defaultdict(list)
    for index, record in enumerate(records):
        groups[find(index)].append(record)
    result = []
    for group in groups.values():
        all_aliases = sorted({alias for row in group for alias in row["identifier_aliases"]})
        group_id = "work-group-" + _hash(all_aliases)[:12]
        for row in group:
            row["leakage_group_id"] = group_id
        if len(group) < 2:
            continue
        dois = sorted({alias for alias in all_aliases if alias.startswith("doi:")})
        result.append({
            "group_id": group_id, "relation_keys": [row["relation_key"] for row in group],
            "citing_ids": sorted({row["citing_id"] for row in group}), "aliases": all_aliases,
            "cross_target": len({row["target_paper_id"] for row in group}) > 1,
            "different_citing_ids": len({row["citing_id"] for row in group}) > 1,
            "multiple_publisher_dois": len(dois) > 1, "publisher_dois": dois,
            "selected_relations": sum(row["candidate_selected"] for row in group),
            "deep_relations": sum(row["selected_for_deep_read"] for row in group),
            "interpretation": "Explicit-ID linkage for review/leakage control, not an automatic merge or independent human version confirmation.",
        })
    return result


def _summary(records: list[dict]) -> dict:
    types = Counter(value for record in records for value in record["observed_source_work_types"])
    return {
        "relations": len(records), "unique_citing_ids": len({row["citing_id"] for row in records}),
        "unique_explicit_alias_groups": len({row["leakage_group_id"] for row in records}),
        "source_work_type_relation_counts": dict(sorted(types.items())),
        "source_type_unavailable": sum(not row["observed_source_work_types"] for row in records),
        "date_precision_counts": dict(sorted(Counter(row["date"]["precision"] or "unknown" for row in records).items())),
        "chronology_counts": dict(sorted(Counter(row["date"]["chronological_order"] for row in records).items())),
        "flag_relation_counts": dict(sorted(Counter(flag for row in records for flag in row["review_flags"]).items())),
        "relations_with_pdf_path_hint": sum(any(item["kind"] == "pdf_path_hint" for item in row["links"]) for row in records),
        "relations_with_any_link": sum(bool(row["links"]) for row in records),
    }


def audit_run(run_dir: Path, metadata_dir: Path | None = None) -> dict:
    """Audit every saved relation, explicitly separating selected80/deep30 subsets."""
    run_dir = Path(run_dir)
    schemas = {"scholar": Envelope[Scholar], "representative_papers": Envelope[list[Paper]],
               "citing_papers": Envelope[dict[str, list[CitingPaper]]], "manifest": Envelope[dict[str, Any]]}
    raw, inputs = {}, {}
    for name, schema in schemas.items():
        path = run_dir / f"{name}.json"
        text = path.read_text(encoding="utf-8")
        schema.model_validate_json(text)
        raw[name] = json.loads(text)
        inputs[_path(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_id = raw["manifest"]["run_id"]
    if any(value["run_id"] != run_id for value in raw.values()):
        raise ValueError("Input core envelopes must share one run_id")
    snapshot_paths = [run_dir / "source_snapshots.json"]
    parent_id = raw["manifest"]["data"].get("source_run_id")
    if parent_id and re.fullmatch(r"[A-Za-z0-9_.-]+", parent_id) and parent_id not in {".", ".."}:
        snapshot_paths.insert(0, run_dir.parent / parent_id / "source_snapshots.json")
    supplemental = {}
    if metadata_dir is not None:
        metadata_dir = Path(metadata_dir)
        metadata_manifest = json.loads((metadata_dir / "manifest.json").read_text(encoding="utf-8"))
        if metadata_manifest["data"].get("source_run_id") != run_id:
            raise ValueError("Supplementary metadata must refer to this exact source run")
        for name in ("manifest", "abstract_supplements", "publication_checks"):
            path = metadata_dir / f"{name}.json"
            supplemental[name] = json.loads(path.read_text(encoding="utf-8"))["data"]
            inputs[_path(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot_paths.extend([metadata_dir / "source_snapshots.json", metadata_dir / "openalex_batch.json"])
    snapshot_paths = list(dict.fromkeys(path for path in snapshot_paths if path.is_file()))
    for path in snapshot_paths:
        inputs[_path(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    index, operations = _index_snapshots(snapshot_paths)
    records = []
    for target_id, group in raw["citing_papers"]["data"].items():
        for position, paper in enumerate(group):
            aliases = identifier_aliases(paper)
            observations = { (item["file"], item["json_pointer"]): item
                             for alias in aliases for item in index.get(alias, []) }
            observations = [observations[key] for key in sorted(observations)]
            work_types = sorted({str(value).casefold() for item in observations for field in item["work_type_fields"]
                                 for value in (field["value"] if isinstance(field["value"], list) else [field["value"]])})
            flags = []
            aggregate_types = {"book", "edited-book", "monograph", "reference-book", "proceedings", "proceedings-series", "journal-issue", "journal-volume"}
            if aggregate_types.intersection(work_types):
                flags.append("aggregate_work_type_observed")
            if aggregate_types.intersection(work_types) and {"article", "conference-paper", "journal-article", "proceedings-article", "preprint"}.intersection(work_types):
                flags.append("source_type_granularity_conflict")
            if "journal-issue" in work_types or "journal-volume" in work_types:
                flags.append("publisher_issue_or_volume_identifier")
            if re.search(r"\b(survey|review|overview|tutorial)\b", paper["title"], re.I):
                flags.append("survey_or_review_title_hint")
            if re.search(r"\b(proceedings|handbook|encyclopedia|textbook|monograph)\b", paper["title"], re.I):
                flags.append("aggregate_title_hint")
            if any(re.search(r"^doi:10\.(?:1007|1561)/978", alias) for alias in aliases):
                flags.append("isbn_like_doi_hint")
            if any(re.fullmatch(r"doi:10\.\d+/[a-z]+\.\d+", alias) for alias in aliases):
                flags.append("series_volume_shaped_doi_hint")
            if any(not item["title"] for item in observations):
                flags.append("source_title_unavailable")
            if any(item["title"] and _title(item["title"]) != _title(paper["title"]) for item in observations):
                flags.append("source_title_variant")
            links = [{"url": url, "kind": link_kind(url), "access_checked": False} for url in paper.get("full_text_candidates", [])]
            if not links:
                flags.append("no_fulltext_link")
            elif not any(item["kind"] == "pdf_path_hint" for item in links):
                flags.append("no_explicit_pdf_path_hint")
            precision = paper.get("publication_date_precision")
            if precision != "day":
                flags.append("date_not_day_precision")
            date = paper.get("publication_date")
            if date and date.endswith("-01-01") and precision != "day":
                flags.append("jan01_not_exact_day")
            if paper.get("chronological_order", "unknown") in {"unknown", "same_year_order_unknown", "earlier"}:
                flags.append("chronology_requires_review")
            if paper.get("selected_for_deep_read") and (not paper.get("candidate_selected") or paper["relation_status"] != "database_confirmed"):
                flags.append("invalid_deep_selection")
            records.append({
                "record_locator": {"file": _path(run_dir / "citing_papers.json"), "json_pointer": f"/data/{_pointer(target_id)}/{position}"},
                "relation_key": [paper["target_paper_id"], paper["citing_id"]],
                "target_paper_id": paper["target_paper_id"], "citing_id": paper["citing_id"],
                "paper_id": paper["paper_id"], "title": paper["title"],
                "candidate_selected": paper.get("candidate_selected", False),
                "selected_for_deep_read": paper.get("selected_for_deep_read", False),
                "relation_status": paper["relation_status"], "identifier_aliases": sorted(aliases),
                "observed_source_work_types": work_types, "source_observations": observations,
                "title_hints_are_labels": False, "review_flags": flags,
                "date": {"year": paper.get("year"), "value": date, "precision": precision,
                         "chronological_order": paper.get("chronological_order", "unknown")},
                "links": links, "human_reviewed": False,
            })
    groups = _groups(records)
    duplicates = [{"relation_key": list(key), "count": count} for key, count in Counter(tuple(row["relation_key"]) for row in records).items() if count > 1]
    title_groups = defaultdict(list)
    for row in records:
        title_groups[_title(row["title"])].append(row)
    title_pairs = [{"title": rows[0]["title"], "relation_keys": [row["relation_key"] for row in rows], "status": "title_only_clue_not_merge"}
                   for rows in title_groups.values() if len({row["citing_id"] for row in rows}) > 1]
    selected = [row for row in records if row["candidate_selected"]]
    deep = [row for row in records if row["selected_for_deep_read"]]
    correction_suggestions = []
    if supplemental:
        supplements = {(item["target_paper_id"], item["citing_id"]): (position, item)
                       for position, item in enumerate(supplemental["abstract_supplements"])}
        for row in records:
            match = supplements.get(tuple(row["relation_key"]))
            if match:
                position, item = match
                row["abstract_supplement"] = {"available": bool(item.get("abstract")), "status": item.get("status"),
                    "source_url": item.get("source_url"), "source_version": item.get("source_version"),
                    "file": _path(metadata_dir / "abstract_supplements.json"), "json_pointer": f"/data/{position}", "queue_modified": False}
            corrected_article_match = "arxiv:2303.16252" in row["identifier_aliases"] or _title(row["title"]) == _title("Zero-Shot Generalizable End-to-End Task-Oriented Dialog System using Context Summarization and Domain Schema")
            if row["citing_id"] == "doi:10.32473/flairs.36" and "journal-issue" in row["observed_source_work_types"] and corrected_article_match:
                correction_suggestions.append({"relation_key": row["relation_key"], "current_doi": "10.32473/flairs.36",
                    "current_registration_type": "journal-issue", "current_registration_title": [],
                    "suggested_article_doi": "10.32473/flairs.36.133072",
                    "primary_urls": ["https://journals.flvc.org/FLAIRS/article/download/133072/137935/247085",
                                     "https://scholars.uky.edu/en/publications/zero-shot-generalizable-end-to-end-task-oriented-dialog-system-us/"],
                    "basis": "Crossref raw metadata plus root agent's publisher-PDF search text (title/authors only) and university publication page (explicit article DOI/title/authors); not independent human gold.",
                    "landing_page_open_succeeded": False,
                    "correction_status": "wrong_article_identifier_corrected_in_sidecar_only",
                    "queue_modified": False, "human_reviewed": False,
                    "remaining_check": "Reconfirm the article-version direct reference and downstream joins before any separately authorized ID migration."})
                row["registration_correction"] = correction_suggestions[-1]
    return {"schema_version": "0.1", "artifact_type": "candidate_quality_audit", "run_id": run_id,
            "created_at": datetime.now(UTC).isoformat(), "source_directory": _path(run_dir),
            "input_sha256": inputs, "network_attempts": 0, "reads_credentials": False,
            "modifies_formal_queue": False, "human_reviewed": False,
            "summary": {"all_saved": _summary(records), "selected": _summary(selected), "deep_read": _summary(deep),
                        "deep_is_subset_of_selected": all(row["candidate_selected"] for row in deep),
                        "duplicate_relation_keys": duplicates, "explicit_alias_groups": groups,
                        "exact_title_different_id_clues": title_pairs},
            "records": records, "source_operations": operations, "correction_suggestions": correction_suggestions,
            "supplementary_metadata": {"directory": _path(metadata_dir), "collection_manifest": supplemental["manifest"],
                "publication_status_counts": dict(Counter(item["status"] for item in supplemental["publication_checks"])),
                "abstract_supplements_available": sum(bool(item.get("abstract")) for item in supplemental["abstract_supplements"]),
                "human_reviewed": False} if supplemental else None,
            "limitations": ["Source work types are unverified source metadata; title/DOI/URL patterns are review clues only.",
                            "No type-based exclusion, semantic/fame judgment, full-text access or new reading allocation is performed.",
                            "Shared identifiers define review/leakage groups, not a validated scholarly-work merge.",
                            "Relation counts and unique citing IDs are distinct; source type counts can overlap when sources disagree."]}


def build_reference(audit: dict, run_dir: Path) -> dict:
    """Prepare diverse, fully pending labels; no current system value is gold."""
    run_dir = Path(run_dir)
    scholar = json.loads((run_dir / "scholar.json").read_text(encoding="utf-8"))["data"]
    representatives = json.loads((run_dir / "representative_papers.json").read_text(encoding="utf-8"))["data"]
    cases = []
    def add(task, rows, question, current, *, seed=False, extra_locators=None, identity_objects=None):
        identifier = f"{task}-{1 + sum(case['task'] == task for case in cases):02}"
        keys = sorted({row["leakage_group_id"] for row in rows}) or ["identity:chen-lu"]
        locators = [row["record_locator"] for row in rows]
        locators.extend({"file": item["file"], "json_pointer": item["json_pointer"]}
                        for row in rows for item in row["source_observations"])
        locators.extend(extra_locators or [])
        unique = {(item["file"], item["json_pointer"]): item for item in locators}
        cases.append({"case_id": identifier, "task": task, "question": question,
                      "objects": identity_objects or [{"target_paper_id": row["target_paper_id"], "citing_id": row["citing_id"],
                                                        "paper_id": row["paper_id"], "title": row["title"]} for row in rows],
                      "source_locators": list(unique.values()), "system_current": current,
                      "leakage_keys": keys, "known_development_seed": seed,
                      "human_gold": {"status": "pending", "human_reviewed": False, "labels": None,
                                     "reviewer": None, "reviewed_at": None, "evidence_locators": None}})
    identity_locator = {"file": _path(run_dir / "scholar.json"), "json_pointer": "/data"}
    for field, question in (("orcid", "Does independently checked evidence connect this ORCID to the intended scholar?"),
                            ("openalex", "Do the two candidate OpenAlex author IDs contain mixed identities or one verified author?"),
                            ("semantic_scholar", "Does this author profile match the target's exact DOI authorship; is completeness independently established?")):
        current = {"identity_status": scholar["identity_status"], "identity_notes": scholar.get("identity_notes", []),
                   "identifiers": {key: value for key, value in scholar.get("external_ids", {}).items() if field in key}}
        if field == "orcid":
            current["orcid"] = scholar.get("orcid")
        prefixes = {"orcid": ("orcid_identity", "publisher_identity"), "openalex": ("anchor_openalex_",),
                    "semantic_scholar": ("anchor_semantic_scholar_", "author_publications_semantic_scholar")}[field]
        primary_locators = [{"file": operation["file"], "json_pointer": operation["json_pointer"]}
                            for operation in audit["source_operations"] if str(operation.get("operation") or "").startswith(prefixes)]
        add("identity", [], question, current, seed=True, extra_locators=[identity_locator, *primary_locators],
            identity_objects=[{"author_id": scholar["author_id"], "name": scholar["name"], "institution": scholar["institution"], "identifier_family": field}])
    for target in representatives:
        rows = [row for row in audit["records"] if row["target_paper_id"] == target["paper_id"]]
        first = next((row for row in rows if row["selected_for_deep_read"]), rows[0] if rows else None)
        second = next((row for row in rows if row["relation_status"] != "database_confirmed"), None)
        if second is None:
            second = next((row for row in rows if row is not first and not row["selected_for_deep_read"]), None)
        for row in (first, second):
            if row:
                add("direct_relation", [row], "Does the citing work directly reference this exact target/version? Inspect the primary reference list; database status is not gold.",
                    {"relation_status": row["relation_status"], "chronological_order": row["date"]["chronological_order"]})
    by_key = {tuple(row["relation_key"]): row for row in audit["records"]}
    for group in audit["summary"]["explicit_alias_groups"][:4]:
        rows = [by_key[tuple(key)] for key in group["relation_keys"][:2]]
        add("deduplication", rows, "Are these the same scholarly work/version family, and separately are they the same target-to-citing relation? Do not merge cross-target relations.",
            {"explicit_shared_id_group": group["group_id"], "different_citing_ids": group["different_citing_ids"],
             "cross_target": group["cross_target"], "multiple_publisher_dois": group["multiple_publisher_dois"]})
    # Include a source's publisher/preprint ID pair even when represented by one saved row.
    version_rows = [row for row in audit["records"] if row["candidate_selected"] and any(a.startswith("doi:") for a in row["identifier_aliases"]) and any(a.startswith("arxiv:") for a in row["identifier_aliases"])]
    version_row = next((row for row in version_rows if "source_title_variant" in row["review_flags"]), version_rows[0] if version_rows else None)
    if version_row:
        add("deduplication", [version_row], "Does the saved publisher DOI/arXiv pair represent the same work, and which publication version supports the citation?",
            {"saved_version_aliases": version_row["identifier_aliases"]})
    date_rows = []
    picard = next((row for row in audit["records"] if "PICARD:" in row["title"]), None)
    if picard:
        date_rows.append(picard)
    for precision in (None, "year", "month", "day"):
        row = next((row for row in audit["records"] if row["candidate_selected"] and row["date"]["precision"] == precision and row not in date_rows), None)
        if row and len(date_rows) < 4:
            date_rows.append(row)
    for row in date_rows:
        target_position = next(i for i, paper in enumerate(representatives) if paper["paper_id"] == row["target_paper_id"])
        target = representatives[target_position]
        chronology_path = run_dir / "chronology_reviews.json"
        extra = [{"file": _path(run_dir / "representative_papers.json"), "json_pointer": f"/data/{target_position}"}]
        if chronology_path.is_file():
            extra.append({"file": _path(chronology_path), "json_pointer": "/data"})
        add("date_order", [row], "For a specified formal/publication or preprint-v1 version pair, are dates and precision sufficient to establish order? Never treat year-precision Jan 1 as an exact day.",
            {"citing": row["date"], "target": {key: target.get(key) for key in ("paper_id", "year", "publication_date", "publication_date_precision")}},
            seed=row is picard, extra_locators=extra)
    for flag in ("aggregate_work_type_observed", "publisher_issue_or_volume_identifier", "survey_or_review_title_hint", "no_explicit_pdf_path_hint"):
        matching = [row for row in audit["records"] if row["candidate_selected"] and flag in row["review_flags"]]
        row = next((row for row in matching if row["selected_for_deep_read"]), matching[0] if matching else None)
        if row:
            add("publication_scope", [row], "Does the identifier resolve to an individual paper, chapter, whole book or proceedings? Record type and granularity without inferring citation intent.",
                {"source_work_types": row["observed_source_work_types"], "rule_clues": row["review_flags"],
                 "sidecar_correction_not_human_gold": row.get("registration_correction")})

    # Cases sharing any work/version key stay together, including cross-target cases.
    changed = True
    while changed:
        changed = False
        for left in cases:
            for right in cases:
                if set(left["leakage_keys"]) & set(right["leakage_keys"]):
                    merged = sorted(set(left["leakage_keys"]) | set(right["leakage_keys"]))
                    if left["leakage_keys"] != merged or right["leakage_keys"] != merged:
                        left["leakage_keys"] = right["leakage_keys"] = merged
                        changed = True
    seeded = {tuple(case["leakage_keys"]) for case in cases if case["known_development_seed"]}
    for case in cases:
        key = tuple(case["leakage_keys"])
        digest = _hash(key)
        case["split_group_id"] = "split-group-" + digest[:12]
        case["proposed_split"] = "development" if key in seeded or int(digest[:8], 16) % 3 else "holdout_candidate"
    return {"schema_version": "0.1", "artifact_type": "member_a_reference_preparation", "reference_version": "v1",
            "created_at": datetime.now(UTC).isoformat(), "source_run_id": audit["run_id"],
            "input_sha256": audit["input_sha256"], "human_reviewed": False, "gold_status": "all_pending",
            "split_status": "proposed_not_locked", "holdout_tuning_prohibited_after_lock": True,
            "independent_test_set_claimed": False, "source_metadata_already_seen": True,
            "target_papers_are_development_anchors": True,
            "sampling": "Purposive difficulty/coverage sample, not random population sampling; metadata was inspected while preparing it.",
            "label_guidance": {"identity": "same_person / mixed_or_different / insufficient_evidence; scope and profile completeness separately explained",
                               "direct_relation": "direct_reference / no_direct_reference / insufficient_evidence",
                               "deduplication": "same_work_family and same_relation are separate nullable human fields; record version evidence",
                               "date_order": "later / same_or_later / earlier / insufficient_precision; specify version pair",
                               "publication_scope": "paper / chapter / book / proceedings / other / insufficient_evidence"},
            "cases": cases, "summary": {"cases": len(cases), "tasks": dict(Counter(case["task"] for case in cases)),
                                          "proposed_splits": dict(Counter(case["proposed_split"] for case in cases)),
                                          "human_gold_completed": 0},
            "evaluation_policy": ["All human labels are pending. No precision, recall, accuracy or quality gain may be computed from system_current.",
                                  "An independent reviewer must inspect primary-source locators, record labels/evidence/name/time, and resolve disagreements.",
                                  "Lock work/version groups and splits before labeling or tuning; keep all cross-target relations and tasks for a work in one split.",
                                  "Known identity/chronology development cases remain development. Proposed holdout is not yet a blind or independent test set.",
                                  "Do not tune rules/prompts on locked holdout labels; any prior exposure must be disclosed and affected groups moved to development."]}


def require_human_reference(reference: dict) -> None:
    """Fail closed before future metric computation when independent labels lack."""
    if reference.get("split_status") != "locked" or not reference.get("cases"):
        raise ValueError("Reference splits are not locked; no evaluation metrics are permitted")
    for case in reference["cases"]:
        gold = case.get("human_gold") or {}
        if gold.get("status") != "completed" or gold.get("human_reviewed") is not True or not gold.get("labels") or not gold.get("reviewer") or not gold.get("reviewed_at") or not gold.get("evidence_locators"):
            raise ValueError("Independent human gold is pending or incomplete; system values cannot be used as gold")


def render_report(audit: dict, reference: dict) -> str:
    selected, deep = audit["summary"]["selected"], audit["summary"]["deep_read"]
    lines = ["# 候选类型与版本审核及评测方案", "", "本报告仅依据已保存的正式 enriched 运行及父运行来源快照离线生成；未联网、未读取凭据、未修改正式队列，也未执行正文语义或名望判断。所有疑点是后续核查入口，不按类型自动删除。", "",
             "## 范围与结果", "", f"正式发现池仍有 {audit['summary']['all_saved']['relations']} 条关系；入选 {selected['relations']} 条、深读 {deep['relations']} 条，深读为入选子集。入选对应 {selected['unique_citing_ids']} 个唯一 citing_id，深读对应 {deep['unique_citing_ids']} 个。相同论文对应不同 target 时保留不同关系。", ""]
    for name, summary in (("80 条入选子集", selected), ("30 条深读子集", deep)):
        lines.extend([f"**{name}：**", "", "- 来源 work type（按关系计数；跨来源可能重叠）：" + "、".join(f"{key}={value}" for key, value in summary['source_work_type_relation_counts'].items()) + f"；无可用来源类型={summary['source_type_unavailable']}。",
                      "- 日期精度：" + "、".join(f"{key}={value}" for key, value in summary["date_precision_counts"].items()) + "。",
                      f"- 带任意全文链接 {summary['relations_with_any_link']} 条，其中 URL 路径具有 PDF 形态提示 {summary['relations_with_pdf_path_hint']} 条；未请求这些链接，不能算全文取得率。",
                      "- 核查提示：" + "、".join(f"{key}={value}" for key, value in summary["flag_relation_counts"].items()) + "。", ""])
    groups = audit["summary"]["explicit_alias_groups"]
    lines.extend([f"发现池中重复联合主键有 {len(audit['summary']['duplicate_relation_keys'])} 组；显式标识关联的多关系组有 {len(groups)} 组，其中不同 citing_id 的组有 {sum(group['different_citing_ids'] for group in groups)} 组。它们是版本/关联核查与评测防泄漏分组，不是已经人工确认的版本合并。", "",
                  "## 入选记录的类型、粒度与链接疑点", "", "以下每条同时注明是否占深读名额；完整来源类型原字段、JSON Pointer、日期、链接分类和版本关联见[机器可读审计](../data/20261206-candidate-quality-audit.json)。survey/review 等题名模式只能说明需要核查，不能作为来源类型或正负引用标签；conference-paper/proceedings-article 也不能直接当作整本论文集。", ""])
    focus = {"aggregate_work_type_observed", "isbn_like_doi_hint", "series_volume_shaped_doi_hint", "survey_or_review_title_hint", "aggregate_title_hint", "no_explicit_pdf_path_hint", "source_type_granularity_conflict", "publisher_issue_or_volume_identifier", "source_title_variant"}
    for record in audit["records"]:
        flags = focus.intersection(record["review_flags"])
        if record["candidate_selected"] and flags:
            lines.append(f"- {'深读' if record['selected_for_deep_read'] else '仅候选'}：{record['title']}；目标 `{record['target_paper_id']}`；citing_id `{record['citing_id']}`；来源类型 {', '.join(record['observed_source_work_types']) or '未知'}；提示 {', '.join(sorted(flags))}。")
            if "source_title_variant" in flags:
                variants = sorted({item["title"] for item in record["source_observations"] if item["title"]})
                lines.append("  来源题名变体：" + " / ".join(variants) + "。这是待核对的版本题名差异，不自动判为不同论文。")
    if audit["supplementary_metadata"]:
        supplement = audit["supplementary_metadata"]
        lines.extend(["", "## 已保存的主来源补查", "",
            "本审核另读取[集中补查目录](../data/20261206-prehandoff-metadata/)的原始响应，来源收集由根代理单独执行，消耗 80 次网络尝试并触及该次共享上限；本审核脚本本身网络请求为 0。", "",
            "Crossref 将 `10.32473/flairs.36` 登记为 `journal-issue`、title 为空，而当前候选题名及 OpenAlex 类型指向单篇 conference-paper，当前记录使用了错误层级的 DOI。根代理核对[出版方 PDF 的检索文本](https://journals.flvc.org/FLAIRS/article/download/133072/137935/247085)中的题名/作者，以及[肯塔基大学成果页](https://scholars.uky.edu/en/publications/zero-shot-generalizable-end-to-end-task-oriented-dialog-system-us/)明确记录的单篇 DOI `10.32473/flairs.36.133072`，题名/作者与 arXiv 对应。article/view 落地页此次打开失败，不声称成功读取该页或正文引用段。纠错仅写入审计 sidecar，不修改冻结 ID；后续正式迁移前仍需核对单篇版本的直接引用和消费端关联。该对象已进入待人工 publication_scope 评测案例。", "",
            "整书 DOI `10.1007/978-3-031-23080-6` 的 Crossref type=book，与 OpenAlex book 一致；这不等于无效引用，但 B 需区分整书、章节和对应 arXiv 版本并定位原文。其他来源类型差异逐项保留，不能按粗粒度 article 标签推定来源一定是期刊论文。", "",
            f"原 6 条缺摘要记录中，补充文件提供 {supplement['abstract_supplements_available']} 条来源摘要；只关联 [abstract_supplements.json](../data/20261206-prehandoff-metadata/abstract_supplements.json)，未覆盖正式数据、未把摘要当引用原文。69 条发表候选的来源核对状态为：" + "、".join(f"{key}={value}" for key, value in supplement["publication_status_counts"].items()) + "。其中 37 条 Crossref 成功，8 条有 ORCID/SJTU 对应佐证、29 条只有姓名匹配；32 条不可用由 18 条无可查 DOI 和 14 条预算停止组成，本次 16 条 issues 均为预算停止。这里只整理来源状态，均未做独立人工复核，不能称 69 条全部归属已确认或发表列表完整。", ""])
    lines.extend(["", "## 版本与日期的处理", "", "DOI、arXiv、OpenAlex 等显式 ID 可连接待核查记录，但不会在本审核中重写 ID 或合并队列。多个 DOI 共享 arXiv、来源题名变体、跨目标相同 citing_id 都需要保留具体版本与关系范围。日期沿用来源 precision；年精度的 01-01 不是精确日期，缺日期不等于没有发表。PICARD 的另存版本日期核对只支持先后关系，不支持语义判断。", "",
                  "## 待人工建立的评测参照", "", f"[member-a-reference-v1.json](../evaluation/member-a-reference-v1.json) 准备了 {len(reference['cases'])} 项有目的的小样本：" + "、".join(f"{key} {value} 项" for key, value in reference["summary"]["tasks"].items()) + "。包含身份冲突、数据库直接引用/待验证线索、跨目标和版本对象对、粗精度日期及文献粒度。每项保存来源文件与 JSON Pointer，system_current 和 human_gold 分开。", "",
                  f"所有 {len(reference['cases'])} 项人工 gold 均 pending、human_reviewed=false，标签及证据留空，当前完成数为 0。拟划分为 " + "、".join(f"{key} {value} 项" for key, value in reference["summary"]["proposed_splits"].items()) + "；相同论文/版本与跨目标关系及跨任务共享对象归在同组。身份和已开发的 PICARD 日期案例留在开发组。", "",
                  "这不是独立测试集：四篇目标作是开发锚点，元数据已经被检查，样本按疑点/多样性选取而非随机抽样。开始标注或调参前应由成员锁定分组与划分，独立核对主源、记录复核者/时间/定位，并对争议样本复核。锁定后承诺不使用 holdout 标签调整规则或提示词；若已有标签暴露，则转开发组并重新留样。", "",
                  "目前不计算 precision、recall、accuracy 或任何收益。后续先报告各任务人工可判定数与未知率，再在明确分母和版本协议下计算适用指标；此小样本不能支持全网召回率。脚本提供 require_human_reference 检查：划分未锁定或任一人工标签/证据未完成即拒绝进入后续计分；不会用系统当前值冒充 gold。", "",
                  "本次首次生成命令如下。复跑时必须将三个输出参数都改成尚不存在的新路径；脚本拒绝覆盖已有审计、评测或报告文件。", "", "```powershell", ".venv\\Scripts\\python.exe scripts/audit_candidate_queue.py --run-dir data/20261206-enriched --metadata data/20261206-prehandoff-metadata --output data/20261206-candidate-quality-audit.json --reference-output evaluation/member-a-reference-v1.json --report-output docs/候选类型与版本审核及评测方案.md", "```", ""])
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=ROOT / "data/20261206-enriched")
    parser.add_argument("--metadata", type=Path, help="Saved supplementary metadata collection; never requests new data")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference-output", type=Path, required=True)
    parser.add_argument("--report-output", type=Path, required=True)
    args = parser.parse_args(argv)
    audit = audit_run(args.run_dir, args.metadata)
    reference = build_reference(audit, args.run_dir)
    outputs = {args.output: json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
               args.reference_output: json.dumps(reference, ensure_ascii=False, indent=2) + "\n",
               args.report_output: render_report(audit, reference)}
    input_paths = {(ROOT / path).resolve() for path in audit["input_sha256"]}
    if len({path.resolve() for path in outputs}) != 3 or any(path.resolve() in input_paths or path.resolve().is_relative_to(args.run_dir.resolve()) for path in outputs):
        raise ValueError("Sidecar outputs must be distinct and outside the frozen run")
    if any(path.exists() or path.is_symlink() for path in outputs):
        raise ValueError("Sidecar output already exists; choose new paths and preserve previous artifacts")
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    print(json.dumps({"run_id": audit["run_id"], "selected": audit["summary"]["selected"]["relations"],
                      "deep": audit["summary"]["deep_read"]["relations"], "reference_cases": len(reference["cases"]),
                      "human_gold_completed": 0, "network_attempts": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
