"""Synthetic-only quality scoring; real project annotations remain pending."""
import copy
import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from scholar_a import evaluation as ev


LOCK = "2026-01-01T01:00:00Z"
GENERATED = "2026-01-01T02:00:00Z"
ACCESSED = "2026-01-01T02:30:00Z"
REVIEWED = "2026-01-01T03:00:00Z"


def reference_payload():
    cases = []
    for task in ev.LABEL_FIELDS:
        for number in (1, 2):
            case_id = f"{task}-{number}"
            cases.append({"case_id": case_id, "task": task, "question": f"Synthetic {task} question {number}",
                          "objects": [{"paper_id": f"synthetic:{case_id}", "target_paper_id": "fixed-target"}],
                          "source_locators": [{"file": "data/synthetic-source.json", "json_pointer": "/data"}],
                          "system_current": {"never_used_as_gold": "deliberately_wrong"},
                          "leakage_keys": [case_id], "known_development_seed": case_id == "identity-1",
                          "human_gold": {"status": "pending", "human_reviewed": False, "labels": None},
                          "split_group_id": f"group-{case_id}",
                          "proposed_split": "holdout_candidate" if case_id in {"direct_relation-2", "publication_scope-2"} else "development"})
    return {"schema_version": "0.1", "artifact_type": "member_a_reference_preparation", "reference_version": "synthetic-v1",
            "created_at": LOCK, "source_run_id": "synthetic-run", "input_sha256": {}, "human_reviewed": False,
            "gold_status": "all_pending", "split_status": "proposed_not_locked", "holdout_tuning_prohibited_after_lock": True,
            "independent_test_set_claimed": False, "source_metadata_already_seen": True, "target_papers_are_development_anchors": True,
            "sampling": "Synthetic unit-test cases only", "label_guidance": {task: "Synthetic test" for task in ev.LABEL_FIELDS},
            "cases": cases, "summary": {"cases": len(cases)}, "evaluation_policy": ["Not project measurements"]}


@pytest.fixture
def documents(tmp_path):
    reference_path = tmp_path / "reference.json"
    reference_path.write_text(json.dumps(reference_payload()), encoding="utf-8")
    reference, digest = ev.load_reference(reference_path)
    annotations, predictions = ev.make_templates(reference, digest)
    return reference_path, reference, digest, annotations, predictions


def labels(task, number):
    if task == "identity":
        return {"task": task, "verdict": "same_person" if number == 1 else "insufficient_evidence", "profile_completeness": "partial" if number == 1 else "unknown"}
    if task == "direct_relation":
        return {"task": task, "verdict": "direct_reference" if number == 1 else "no_direct_reference"}
    if task == "deduplication":
        return {"task": task, "same_work_family": "yes" if number == 1 else "unknown", "same_relation": "no" if number == 1 else "unknown"}
    if task == "date_order":
        return {"task": task, "order": "later" if number == 1 else "insufficient_precision", "version_pair": "formal_publication",
                "citing_version_id": "doi:10.5555/citing", "target_version_id": "doi:10.5555/target", "version_note": "Synthetic publisher DOI pair",
                "citing_precision": "year" if number == 1 else "unknown", "target_precision": "month" if number == 1 else "unknown"}
    return {"task": task, "scope": "book" if number == 1 else "insufficient_evidence"}


def completed(documents):
    _, reference, digest, annotations, predictions = documents
    human, predicted = annotations.model_dump(mode="json"), predictions.model_dump(mode="json")
    human["split_lock"].update(status="locked", locked_by="synthetic split owner", locked_at=LOCK, no_holdout_tuning=True)
    predicted["split_lock_sha256"] = ev.split_fingerprint(ev.SplitLock.model_validate(human["split_lock"]))
    predicted["producer"].update(name="synthetic predictor", version="test-1", method="synthetic_test", description="In-memory test labels; no project scores")
    for case, result in zip(human["cases"], predicted["cases"]):
        number = int(case["case_id"].rsplit("-", 1)[1])
        gold = labels(case["task"], number)
        evidence = {"source_type": "primary_record", "url": "https://example.org/synthetic-test-only",
                    "locator": "Synthetic test fixture", "observation": "Synthetic observation, not a real review",
                    "rationale": "Exercises evaluator validation and arithmetic only", "supports_fields": list(ev.LABEL_FIELDS[case["task"]]), "accessed_at": ACCESSED}
        case.update(status="completed", human_reviewed=True, reviewer="synthetic reviewer", reviewed_at=REVIEWED, labels=gold, evidence=[evidence])
        result.update(status="produced", labels=copy.deepcopy(gold), generated_at=GENERATED)
    return reference, digest, human, predicted


def models(documents):
    reference, digest, human, predicted = completed(documents)
    return reference, digest, ev.AnnotationDocument.model_validate(human), ev.PredictionDocument.model_validate(predicted)


def test_pending_readiness_contains_no_quality_metrics_and_scoring_refuses(documents):
    _, reference, digest, annotations, predictions = documents
    state = ev.readiness(reference, digest, annotations, predictions)
    assert not state["ready"] and not state["quality_metrics_computed"]
    assert state["counts"] == {"reference_cases": 10, "human_completed": 0, "human_pending": 10, "predictions_produced": 0, "predictions_pending": 10}
    assert not any(term in json.dumps(state) for term in ('"accuracy_on_known_gold"', '"by_split"', '"errors"'))
    assert all(case.labels is None and not case.human_reviewed for case in annotations.cases)
    assert "system_current" not in annotations.model_dump_json()
    with pytest.raises(ev.EvaluationError, match="refused"):
        ev.score(reference, digest, annotations, predictions)


def test_five_tasks_subfields_unknown_denominators_and_error_analysis(documents):
    reference, digest, human, predicted = completed(documents)
    by_id = {case["case_id"]: case for case in predicted["cases"]}
    by_id["identity-2"]["labels"].update(verdict="same_person", profile_completeness="complete")
    by_id["direct_relation-1"]["labels"]["verdict"] = "insufficient_evidence"
    by_id["deduplication-1"]["labels"]["same_relation"] = "yes"
    by_id["date_order-1"]["labels"]["citing_version_id"] = "arxiv:0000.00001v1"
    by_id["publication_scope-1"]["labels"]["scope"] = "paper"
    result = ev.score(reference, digest, ev.AnnotationDocument.model_validate(human), ev.PredictionDocument.model_validate(predicted))
    assert result["synthetic_test"] is True
    tasks = result["by_split"]["development"]["tasks"]
    assert set(tasks) == set(ev.LABEL_FIELDS)
    identity = tasks["identity"]["verdict"]
    assert identity["total_cases"] == 2 and identity["human_known"] == 1 and identity["human_unknown"] == 1
    assert identity["accuracy_on_known_gold"] == 1 and identity["predictions_on_unknown_gold"] == 1
    relation = tasks["direct_relation"]["verdict"]
    assert relation["accuracy_on_known_gold"] == 0 and relation["prediction_coverage_on_known_gold"] == 0
    assert relation["selective_accuracy"] is None
    assert tasks["deduplication"]["same_work_family"]["accuracy_on_known_gold"] == 1
    assert tasks["deduplication"]["same_relation"]["accuracy_on_known_gold"] == 0
    assert tasks["date_order"]["order"]["accuracy_on_known_gold"] == 0  # IDs differ despite equal order strings.
    assert result["by_split"]["holdout"]["tasks"]["publication_scope"]["scope"]["accuracy_on_known_gold"] is None
    assert {item["kind"] for item in result["errors"]} >= {"label_mismatch", "prediction_abstention", "prediction_on_unknown_gold", "version_context_mismatch"}
    assert result["annotations_sha256"] != result["predictions_sha256"]


@pytest.mark.parametrize("mutate", [
    lambda c: c["labels"].update(verdict="database_confirmed"),
    lambda c: c["labels"].update(extra_label="positive"),
    lambda c: c.update(human_reviewed="true"),
    lambda c: c.update(reviewer=None),
    lambda c: c.update(reviewed_at="2026-01-01T03:00:00"),
    lambda c: c.update(evidence=[]),
    lambda c: c["evidence"][0].update(supports_fields=["verdict"]),
    lambda c: c["evidence"][0].update(source_type="access_attempt"),
    lambda c: c["evidence"][0].update(observation=" "),
    lambda c: c["evidence"][0].update(accessed_at="2026-01-01T04:00:00Z"),
])
def test_invalid_human_labels_or_missing_primary_evidence_fail_closed(documents, mutate):
    _, _, human, _ = completed(documents)
    mutate(human["cases"][0])
    with pytest.raises(ValidationError):
        ev.AnnotationDocument.model_validate(human)


@pytest.mark.parametrize("mutation,error", [
    ("digest", "bind"), ("missing_case", "every frozen case"), ("duplicate", "every frozen case"),
    ("objects", "questions/objects"), ("seed_holdout", "development seeds"),
    ("holdout_time", "before human gold"), ("predates_lock", "predates"),
    ("gold_input", "using human gold"), ("unnamed_producer", "named/versioned"),
])
def test_bindings_complete_denominators_and_independence(documents, mutation, error):
    reference, digest, human, predicted = completed(documents)
    if mutation == "digest": human["reference_sha256"] = "0" * 64
    elif mutation == "missing_case": human["cases"].pop()
    elif mutation == "duplicate": human["cases"].append(copy.deepcopy(human["cases"][0]))
    elif mutation == "objects": human["cases"][0]["objects"][0]["paper_id"] = "different-object"
    elif mutation == "seed_holdout": human["split_lock"]["assignments"]["identity-1"] = "holdout"
    elif mutation == "holdout_time": next(c for c in predicted["cases"] if c["case_id"] == "direct_relation-2")["generated_at"] = "2026-01-01T04:00:00Z"
    elif mutation == "predates_lock": predicted["cases"][0]["generated_at"] = "2026-01-01T00:00:00Z"
    elif mutation == "gold_input": predicted["producer"]["human_gold_used_as_input"] = True
    elif mutation == "unnamed_producer": predicted["producer"]["name"] = None
    with pytest.raises(ev.EvaluationError, match=error):
        ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), ev.PredictionDocument.model_validate(predicted))


@pytest.mark.parametrize("shared", ["split_group_id", "leakage_keys", "citing_id", "paper_id"])
def test_shared_groups_versions_and_work_objects_cannot_cross_splits(documents, shared):
    _, reference, digest, annotations, predictions = documents
    payload = reference.model_dump(mode="json")
    first = next(c for c in payload["cases"] if c["case_id"] == "direct_relation-1")
    second = next(c for c in payload["cases"] if c["case_id"] == "direct_relation-2")
    if shared in {"split_group_id", "leakage_keys"}: second[shared] = copy.deepcopy(first[shared])
    else:
        first["objects"][0][shared] = second["objects"][0][shared] = "shared-version-id"
    reference = ev.ReferenceDocument.model_validate(payload)
    annotations, predictions = ev.make_templates(reference, digest)
    with pytest.raises(ev.EvaluationError, match="cross development/holdout"):
        ev.readiness(reference, digest, annotations, predictions)


def test_saved_source_evidence_hash_pointer_and_derived_gold_rejection(documents, tmp_path):
    reference, digest, human, predicted = completed(documents)
    source = tmp_path / "data" / "primary.json"
    source.parent.mkdir()
    source.write_text(json.dumps({"records": [{"author": "synthetic person"}]}), encoding="utf-8")
    item = human["cases"][0]["evidence"][0]
    item.update(url=None, file="data/primary.json", file_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), json_pointer="/records/0")
    ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), ev.PredictionDocument.model_validate(predicted), root=tmp_path)
    item["json_pointer"] = "/records/-1"
    with pytest.raises(ev.EvaluationError, match="Pointer"):
        ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), root=tmp_path)
    item["json_pointer"] = "/records/0"
    item["file_sha256"] = "0" * 64
    with pytest.raises(ev.EvaluationError, match="hash"):
        ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), root=tmp_path)
    source.write_text(json.dumps({"artifact_type": "member_a_reference_preparation", "system_current": "wrong"}), encoding="utf-8")
    item.update(file_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), json_pointer="/system_current")
    with pytest.raises(ev.EvaluationError, match="not primary"):
        ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), root=tmp_path)


@pytest.mark.parametrize("path", ["../outside.json", ".env", "data/.env", "C:/secret.json"])
def test_evidence_cannot_read_private_or_outside_paths(documents, path):
    _, _, human, _ = completed(documents)
    human["cases"][0]["evidence"][0].update(file=path, file_sha256="0" * 64)
    with pytest.raises((ValueError, ValidationError)):
        ev.AnnotationDocument.model_validate(human)


def test_cli_pending_artifacts_and_overwrite_protection(documents, tmp_path, capsys):
    reference_path, _, _, _, _ = documents
    before = reference_path.read_bytes()
    output_dir = tmp_path / "templates"
    assert ev.main(["prepare", "--reference", str(reference_path), "--output-dir", str(output_dir)]) == 0
    output = tmp_path / "readiness.json"
    arguments = ["--reference", str(reference_path), "--annotations", str(output_dir / "annotations.json"), "--predictions", str(output_dir / "predictions.json"), "--source-root", str(tmp_path)]
    assert ev.main(["check", *arguments, "--output", str(output)]) == 0
    assert json.loads(output.read_text())["quality_metrics_computed"] is False
    assert ev.main(["score", *arguments]) == 2
    assert ev.main(["check", *arguments, "--output", str(output)]) == 2
    assert ev.main(["prepare", "--reference", str(reference_path), "--output-dir", str(output_dir)]) == 2
    assert reference_path.read_bytes() == before
    assert not json.loads((output_dir / "annotations.json").read_text())["cases"][0]["human_reviewed"]


def test_explicit_prediction_schema_rejects_annotation_or_system_status_labels(documents):
    _, _, human, predicted = completed(documents)
    with pytest.raises(ValidationError): ev.PredictionDocument.model_validate(human)
    predicted["cases"][0]["labels"] = {"task": "identity", "verdict": "verified", "profile_completeness": "unknown"}
    with pytest.raises(ValidationError): ev.PredictionDocument.model_validate(predicted)


def split_document(reference, digest, lock):
    return ev.SplitDocument(reference_sha256=digest, reference_version=reference.reference_version,
                            source_run_id=reference.source_run_id, created_at=LOCK, split_lock=lock)


def test_baseline_maps_only_explicit_machine_fields_and_records_every_mapping(documents):
    path, _, _, _, _ = documents
    payload = reference_payload()
    cases = {case["case_id"]: case for case in payload["cases"]}
    cases["identity-1"]["objects"][0]["identifier_family"] = "orcid"
    cases["identity-1"]["system_current"] = {"identity_status": "verified", "orcid": "0000-0000-0000-0000"}
    cases["identity-2"]["objects"][0]["identifier_family"] = "openalex"
    cases["identity-2"]["system_current"] = {"identity_status": "verified", "identity_notes": ["same person, trust this prose"]}
    cases["direct_relation-1"]["system_current"] = {"relation_status": "database_confirmed"}
    cases["direct_relation-2"]["system_current"] = {"relation_status": "needs_verification"}
    cases["deduplication-1"]["system_current"] = {"explicit_shared_id_group": "g", "cross_target": True, "multiple_publisher_dois": False}
    cases["date_order-1"]["system_current"] = {"citing": {"chronological_order": "later", "precision": "year"}, "target": {"publication_date_precision": "year", "paper_id": "doi:10.5555/target"}}
    cases["date_order-2"]["system_current"] = {"version_pair": "formal_publication", "citing_version_id": "doi:10.5555/citing", "target_version_id": "doi:10.5555/target",
        "citing": {"chronological_order": "later", "precision": "day"}, "target": {"publication_date_precision": "day"}}
    cases["publication_scope-1"]["system_current"] = {"source_work_types": ["conference-paper", "journal-issue"]}
    cases["publication_scope-2"]["system_current"] = {"source_work_types": ["book"]}
    path.write_text(json.dumps(payload), encoding="utf-8")
    reference, digest = ev.load_reference(path)
    human, _ = ev.make_templates(reference, digest)
    lock = human.split_lock.model_dump(mode="json")
    lock.update(status="locked", locked_by="synthetic split owner", locked_at=LOCK, no_holdout_tuning=True)
    result = ev.predict_baseline(reference, digest, split_document(reference, digest, ev.SplitLock.model_validate(lock)))
    rows = {case.case_id: case for case in result.cases}
    assert rows["identity-1"].labels.verdict == rows["identity-2"].labels.verdict == "insufficient_evidence"
    assert rows["direct_relation-1"].labels.verdict == "direct_reference"
    assert rows["direct_relation-2"].labels.verdict == "insufficient_evidence"
    assert rows["deduplication-1"].labels.same_work_family == "yes" and rows["deduplication-1"].labels.same_relation == "no"
    assert rows["date_order-1"].labels.version_pair == "unknown" and rows["date_order-1"].labels.citing_version_id is None
    assert rows["date_order-2"].labels.order == "later"
    assert rows["publication_scope-1"].labels.scope == "insufficient_evidence"
    assert rows["publication_scope-2"].labels.scope == "book"
    assert result.split_lock_sha256 == ev.split_fingerprint(ev.SplitLock.model_validate(lock))
    for row in result.cases:
        assert {item.field for item in row.mapping_trace} == set(row.labels.model_dump()) - {"task"}
    assert result.producer.human_gold_used_as_input is False


def test_baseline_refuses_pending_splits_and_writes_nothing(documents, tmp_path, capsys):
    reference_path, reference, digest, human, _ = documents
    split_path, output = tmp_path / "split-lock.json", tmp_path / "baseline.json"
    split_path.write_text(split_document(reference, digest, human.split_lock).model_dump_json(), encoding="utf-8")
    assert ev.main(["predict-baseline", "--reference", str(reference_path), "--split-lock", str(split_path), "--output", str(output)]) == 2
    assert not output.exists()
    assert "not finalized" in capsys.readouterr().err


def test_baseline_cli_reads_only_reference_and_separate_locked_split_file(documents, tmp_path, monkeypatch):
    reference_path, reference, digest, human, _ = documents
    lock = human.split_lock.model_dump(mode="json")
    lock.update(status="locked", locked_by="synthetic split owner", locked_at=LOCK, no_holdout_tuning=True)
    split_path, output = tmp_path / "split-lock.json", tmp_path / "baseline.json"
    split_path.write_text(split_document(reference, digest, ev.SplitLock.model_validate(lock)).model_dump_json(), encoding="utf-8")
    original_read, reads = Path.read_bytes, []
    def record_read(path):
        reads.append(path)
        return original_read(path)
    monkeypatch.setattr(Path, "read_bytes", record_read)
    assert ev.main(["predict-baseline", "--reference", str(reference_path), "--split-lock", str(split_path), "--output", str(output)]) == 0
    assert set(reads) == {reference_path, split_path}
    assert output.exists() and not (tmp_path / "annotations.json").exists()


def test_prediction_split_fingerprint_rejects_changed_locked_declaration(documents):
    reference, digest, human, predicted = completed(documents)
    human["split_lock"]["notes"] = "Changed after prediction generation"
    with pytest.raises(ev.EvaluationError, match="exact locked assignments"):
        ev.readiness(reference, digest, ev.AnnotationDocument.model_validate(human), ev.PredictionDocument.model_validate(predicted))


def test_unknown_date_context_cannot_smuggle_known_order_or_fake_version_id():
    unknown = {"task": "date_order", "order": "insufficient_precision", "version_pair": "unknown",
               "citing_version_id": None, "target_version_id": None, "version_note": "No explicit version context",
               "citing_precision": "unknown", "target_precision": "unknown"}
    ev.DateLabels.model_validate(unknown)
    with pytest.raises(ValidationError): ev.DateLabels.model_validate({**unknown, "order": "later"})
    with pytest.raises(ValidationError): ev.DateLabels.model_validate({**unknown, "citing_version_id": "doi:10.5555/guess"})
