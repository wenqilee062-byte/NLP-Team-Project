"""Offline audit invariants: clues are not labels and frozen queues stay intact."""
import copy
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest


SPEC = importlib.util.spec_from_file_location("candidate_audit", Path(__file__).resolve().parents[1] / "scripts/audit_candidate_queue.py")
audit_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit_module)


def write_envelope(path, data, run_id="source-run"):
    path.write_text(json.dumps({"schema_version": "0.1", "run_id": run_id,
                               "created_at": "2026-12-06T00:00:00Z", "data": data}), encoding="utf-8")


@pytest.fixture
def frozen(tmp_path):
    path = tmp_path / "source-run"
    path.mkdir()
    author = {"author_id": "author", "name": "Lu Chen", "institution": "SJTU", "homepage": "https://example.org", "identity_status": "verified"}
    targets = [{"paper_id": "target-a", "title": "Target A", "year": 2020}, {"paper_id": "target-b", "title": "Target B", "year": 2021}]
    book = {"paper_id": "doi:10.1007/978-test", "citing_id": "doi:10.1007/978-test", "target_paper_id": "target-a",
            "title": "A Whole Book", "year": 2023, "publication_date": "2023-01-01", "publication_date_precision": "year",
            "chronological_order": "later", "relation_status": "database_confirmed", "candidate_selected": True,
            "selected_for_deep_read": True, "external_ids": {"doi": "10.1007/978-test", "arxiv": "2301.00001v2", "openalex": "W1"},
            "full_text_candidates": ["https://doi.org/10.1007/978-test"]}
    survey = {**book, "paper_id": "doi:10.5555/survey", "citing_id": "doi:10.5555/survey", "title": "A Survey of Tests",
              "selected_for_deep_read": False, "publication_date_precision": "day", "publication_date": "2023-02-04",
              "external_ids": {"doi": "10.5555/survey", "openalex": "W2"}, "full_text_candidates": ["https://example.org/a.pdf?version=2"]}
    issue = {**book, "paper_id": "doi:10.32473/flairs.36", "citing_id": "doi:10.32473/flairs.36", "title": "Individual Paper Title",
             "external_ids": {"doi": "10.32473/flairs.36", "openalex": "W3", "arxiv": "2303.16252"}, "selected_for_deep_read": False}
    alias = {**book, "paper_id": "arxiv:2301.00001", "citing_id": "arxiv:2301.00001", "target_paper_id": "target-b",
             "external_ids": {"arxiv": "https://arxiv.org/abs/2301.00001v1", "doi": "10.5555/other-publisher"}}
    values = {"scholar": author, "representative_papers": targets,
              "citing_papers": {"target-a": [book, survey, issue, copy.deepcopy(book)], "target-b": [alias]},
              "manifest": {"run_role": "delivery"}}
    for name, value in values.items():
        write_envelope(path / f"{name}.json", value)
    sources = {"A1": {"operation": {"operation": "citing_openalex_target-a", "target": "target-a"}, "response": {"results": [
        {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1007/978-test", "title": "A Whole Book", "type": "book"},
        {"id": "https://openalex.org/W2", "doi": "https://doi.org/10.5555/survey", "title": "A Survey of Tests", "type": "article",
         "primary_location": {"source": {"type": "conference"}}},
        {"id": "https://openalex.org/W3", "doi": "https://doi.org/10.32473/flairs.36", "title": "Individual Paper Title", "type": "conference-paper"},
    ]}}}
    write_envelope(path / "source_snapshots.json", sources)
    return path


def test_audit_preserves_sources_and_distinguishes_type_from_title_and_container(frozen):
    before = {path.name: path.read_bytes() for path in frozen.iterdir()}
    with patch("socket.create_connection", side_effect=AssertionError("network forbidden")):
        result = audit_module.audit_run(frozen)
    assert result["summary"]["selected"]["relations"] == 5
    assert result["summary"]["deep_read"]["relations"] == 3
    assert result["summary"]["deep_is_subset_of_selected"]
    row = next(row for row in result["records"] if row["title"] == "A Survey of Tests")
    assert row["observed_source_work_types"] == ["article"]
    assert "survey_or_review_title_hint" in row["review_flags"]
    assert not row["title_hints_are_labels"] and not row["human_reviewed"]
    assert "aggregate_work_type_observed" not in row["review_flags"]
    assert before == {path.name: path.read_bytes() for path in frozen.iterdir()}


def test_duplicate_relations_and_conflicting_publisher_aliases_are_only_reported(frozen):
    result = audit_module.audit_run(frozen)
    assert result["summary"]["duplicate_relation_keys"] == [{"relation_key": ["target-a", "doi:10.1007/978-test"], "count": 2}]
    group = result["summary"]["explicit_alias_groups"][0]
    assert group["cross_target"] and group["different_citing_ids"] and group["multiple_publisher_dois"]
    assert len(group["relation_keys"]) == 3
    assert len(result["records"]) == 5
    assert not result["modifies_formal_queue"]


def test_pdf_and_date_hints_do_not_claim_access_or_exact_date(frozen):
    result = audit_module.audit_run(frozen)
    book = result["records"][0]
    assert "jan01_not_exact_day" in book["review_flags"]
    assert "no_explicit_pdf_path_hint" in book["review_flags"]
    assert book["links"][0]["access_checked"] is False
    assert audit_module.link_kind("https://arxiv.org/pdf/2301.00001") == "pdf_path_hint"
    assert audit_module.link_kind("https://example.org/article/download/123/456") == "download_endpoint_hint"
    assert audit_module.link_kind("https://example.org/paper.pdf?download=1") == "pdf_path_hint"
    assert audit_module.link_kind("https://example.org/?name=paper.pdf") == "landing_or_other_url"
    assert audit_module.link_kind("file:///secret.pdf") == "invalid_http_url"


def test_source_issue_with_empty_title_is_retained_and_does_not_change_doi(frozen, tmp_path):
    metadata = tmp_path / "metadata"
    metadata.mkdir()
    write_envelope(metadata / "manifest.json", {"source_run_id": "source-run", "network_attempts": 80}, "audit-run")
    write_envelope(metadata / "source_snapshots.json", {
        "https://api.crossref.org/works/10.32473/flairs.36": {"message": {"DOI": "10.32473/flairs.36", "type": "journal-issue", "title": []}}}, "audit-run")
    write_envelope(metadata / "openalex_batch.json", {"results": []}, "audit-run")
    write_envelope(metadata / "abstract_supplements.json", [{"target_paper_id": "target-a", "citing_id": "doi:10.32473/flairs.36",
                   "abstract": "Source abstract", "status": "available", "source_url": "https://example.org/abstract"}], "audit-run")
    write_envelope(metadata / "publication_checks.json", [{"status": "publisher_name_only"}], "audit-run")
    result = audit_module.audit_run(frozen, metadata)
    row = next(row for row in result["records"] if row["citing_id"] == "doi:10.32473/flairs.36")
    assert row["observed_source_work_types"] == ["conference-paper", "journal-issue"]
    assert "source_title_unavailable" in row["review_flags"]
    assert "source_type_granularity_conflict" in row["review_flags"]
    assert row["abstract_supplement"]["available"] and not row["abstract_supplement"]["queue_modified"]
    assert result["correction_suggestions"][0]["suggested_article_doi"] == "10.32473/flairs.36.133072"
    assert row["citing_id"] == "doi:10.32473/flairs.36"
    reference = audit_module.build_reference(result, frozen)
    correction_cases = [case for case in reference["cases"] if case["system_current"].get("sidecar_correction_not_human_gold")]
    assert len(correction_cases) == 1
    assert correction_cases[0]["human_gold"]["labels"] is None
    # A shared issue DOI alone cannot identify which article should replace it.
    source = json.loads((frozen / "citing_papers.json").read_text(encoding="utf-8"))
    source["data"]["target-a"][2]["external_ids"].pop("arxiv")
    (frozen / "citing_papers.json").write_text(json.dumps(source), encoding="utf-8")
    assert audit_module.audit_run(frozen, metadata)["correction_suggestions"] == []


def test_reference_labels_stay_pending_and_linked_objects_share_split(frozen):
    result = audit_module.audit_run(frozen)
    reference = audit_module.build_reference(result, frozen)
    assert not reference["independent_test_set_claimed"]
    assert reference["summary"]["human_gold_completed"] == 0
    assert {case["task"] for case in reference["cases"]} >= {"identity", "direct_relation", "deduplication", "date_order"}
    for case in reference["cases"]:
        assert case["source_locators"]
        assert case["human_gold"]["status"] == "pending"
        assert case["human_gold"]["human_reviewed"] is False
        assert case["human_gold"]["labels"] is None
        if case["known_development_seed"]:
            assert case["proposed_split"] == "development"
    for left in reference["cases"]:
        for right in reference["cases"]:
            if set(left["leakage_keys"]) & set(right["leakage_keys"]):
                assert left["split_group_id"] == right["split_group_id"]
                assert left["proposed_split"] == right["proposed_split"]
    with pytest.raises(ValueError, match="not locked"):
        audit_module.require_human_reference(reference)
    reference["split_status"] = "locked"
    with pytest.raises(ValueError, match="human gold is pending"):
        audit_module.require_human_reference(reference)


def test_outputs_cannot_overwrite_frozen_input(frozen, tmp_path):
    original = (frozen / "citing_papers.json").read_bytes()
    with pytest.raises(ValueError, match="outside the frozen run"):
        audit_module.main(["--run-dir", str(frozen), "--output", str(frozen / "citing_papers.json"),
                           "--reference-output", str(tmp_path / "reference.json"), "--report-output", str(tmp_path / "report.md")])
    assert (frozen / "citing_papers.json").read_bytes() == original


def test_existing_sidecar_blocks_all_outputs_without_overwriting(frozen, tmp_path):
    existing = tmp_path / "audit.json"
    existing.write_text("preserve previous audit", encoding="utf-8")
    reference, report = tmp_path / "new-reference.json", tmp_path / "new-report.md"
    with pytest.raises(ValueError, match="already exists"):
        audit_module.main(["--run-dir", str(frozen), "--output", str(existing),
                           "--reference-output", str(reference), "--report-output", str(report)])
    assert existing.read_text(encoding="utf-8") == "preserve previous audit"
    assert not reference.exists() and not report.exists()
