"""Offline consumer checks must not confuse valid worksheets with reviewed evidence."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scholar_a.consumer import ConsumerError, handoff_summary, paper_locator, read_handoff, validate_review_results
from scholar_a.handoff import export_handoff


DOIS = ("10.18653/v1/2021.acl-long.198", "10.18653/v1/d18-1299",
        "10.1609/aaai.v34i05.6250", "10.18653/v1/2021.naacl-main.441")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_handoff(root):
    source, handoff = root / "source", root / "handoff"
    source.mkdir()
    representatives = [{"paper_id": f"target:{i}", "title": f"Target {i}", "external_ids": {"doi": doi}}
                       for i, doi in enumerate(DOIS)]
    limits = {f"target:{i}": count for i, count in enumerate((10, 10, 5, 5))}
    groups = {}
    for i, (target, count) in enumerate(limits.items()):
        rows = []
        for j in range(count):
            key = "shared" if i < 2 and j == 0 else f"{i}-{j}"
            rows.append({"paper_id": f"paper:{key}", "citing_id": f"citing:{key}", "target_paper_id": target,
                         "external_ids": {"doi": f"10.5555/{key}"},
                         "title": f"Synthetic paper {key}", "abstract": "Synthetic abstract" if j == 0 else None,
                         "candidate_selected": True, "selected_for_deep_read": True,
                         "relation_status": "database_confirmed", "chronological_order": "later",
                         "full_text_candidates": [f"https://example.org/{key}.pdf"],
                         "sources": [{"source": "openalex", "url": f"https://example.org/metadata/{key}",
                                      "retrieved_at": "2026-12-06T00:00:00Z"}]})
        groups[target] = rows
    values = {
        "scholar": {"author_id": "scholar", "name": "Lu Chen", "institution": "SJTU", "homepage": "https://example.org/chen", "identity_status": "verified"},
        "representative_papers": representatives, "citing_papers": groups,
        "manifest": {"run_role": "delivery", "status": "complete", "mode": "full", "representatives": 4,
                     "candidate_selected": 30, "selected_for_deep_read": 30, "total_deep_read_limit": 30,
                     "per_target_deep_read_limits": limits, "identity_status": "verified"},
        "chronology_reviews": [],
    }
    for name, data in values.items():
        write_json(source / f"{name}.json", {"schema_version": "0.1", "run_id": "frozen-test",
                                            "created_at": "2026-12-06T00:00:00Z", "data": data})
    export_handoff(source, handoff)
    return handoff


def mark_verified(row, *, evidence_id="test-evidence-1"):
    result = copy.deepcopy(row)
    result.update(status="reviewed", check_status="verified", labels=["method_use"], unknown_reason=None,
                  evidence_id=evidence_id, quote="Synthetic test quotation, not real paper evidence.",
                  version="Synthetic publisher version", check_scope="Synthetic section 3", url="https://example.org/source.pdf",
                  pdf_page=2, section="3", full_text_status="available", include_in_main=True,
                  inclusion_reason="Synthetic test reason", relation_verified=True)
    return result


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.handoff = make_handoff(self.root)
        self.package = read_handoff(self.handoff)
        self.template = read_json(self.handoff / "review_template.json")
        self.results = self.root / "review_results.json"

    def validate_rows(self, rows, **envelope_changes):
        envelope = {**self.template, **envelope_changes, "data": rows}
        write_json(self.results, envelope)
        return validate_review_results(self.package, self.results)

    def test_reading_preserves_30_relations_29_ids_and_five_original_pilot_rows(self):
        before = {path.name: path.read_bytes() for path in self.handoff.iterdir()}
        original_getenv = os.getenv
        forbidden_env = {"openalex_api_key", "semantic_scholar_api_key", "s2_api_key", "scholar_http_proxy",
                         "http_proxy", "https_proxy", "all_proxy", "no_proxy"}

        def guarded_getenv(name, default=None):
            if name.casefold() in forbidden_env:
                raise AssertionError("Offline consumption must not read project credentials or proxy settings")
            # Pydantic may first build a generic Envelope schema in this test
            # and read PYDANTIC_DISABLE_PLUGINS. That library configuration is
            # unrelated to project credentials; blocking it makes test order matter.
            return original_getenv(name, default)

        with patch("socket.create_connection", side_effect=AssertionError("No HTTP allowed")), \
                patch("os.getenv", side_effect=guarded_getenv):
            summary = handoff_summary(read_handoff(self.handoff))
        self.assertEqual((summary["reading_relations"], summary["unique_citing_ids"], summary["pilot_relations"]), (30, 29, 5))
        self.assertEqual(summary["pilot"][0]["title"], "Synthetic paper shared")
        self.assertTrue(summary["pilot"][0]["abstract_available"])
        self.assertFalse(summary["pilot"][1]["abstract_available"])
        self.assertEqual(summary["pilot"][0]["source_urls"], ["https://example.org/metadata/shared"])
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.handoff.iterdir()})

    def test_every_handoff_envelope_including_optional_time_review_must_share_run(self):
        for name in ("scholar", "representative_papers", "reading_queue", "pilot_queue", "review_template", "chronology_reviews"):
            with self.subTest(name=name):
                path = self.handoff / f"{name}.json"
                original = path.read_text(encoding="utf-8")
                envelope = json.loads(original)
                envelope["run_id"] = "wrong-run"
                write_json(path, envelope)
                with self.assertRaises(ConsumerError):
                    read_handoff(self.handoff)
                path.write_text(original, encoding="utf-8")

    def test_missing_optional_time_review_is_allowed(self):
        (self.handoff / "chronology_reviews.json").unlink()
        self.assertIsNone(read_handoff(self.handoff).chronology_reviews)

    def supplement_envelope(self):
        first = self.template["data"][1]
        return {"schema_version": "0.1", "run_id": "frozen-test", "created_at": "2026-12-06T02:00:00Z",
                "data": {"source_audit_run_id": "separate-audit-run",
                         "abstract_supplements": [{"target_paper_id": first["target_paper_id"], "citing_id": first["citing_id"],
                                                   "abstract": "Synthetic supplemental abstract", "source_url": "https://example.org/arxiv-record",
                                                   "source_version": "arxiv_version_unspecified"}],
                         "identifier_corrections": [{"target_paper_id": first["target_paper_id"], "citing_id": first["citing_id"],
                                                     "original_doi": "10.5555/0-1", "corrected_doi": "10.5555/new",
                                                     "source_urls": ["https://example.org/publisher"]}]}}

    def test_optional_supplements_are_separate_and_never_mutate_frozen_records(self):
        before = (self.handoff / "reading_queue.json").read_bytes()
        write_json(self.handoff / "metadata_supplements.json", self.supplement_envelope())
        package = read_handoff(self.handoff)
        summary = handoff_summary(package)
        self.assertEqual(package.metadata_supplements["source_audit_run_id"], "separate-audit-run")
        self.assertTrue(summary["metadata_supplements"]["present"])
        self.assertEqual(summary["metadata_supplements"]["abstracts_available"], 1)
        self.assertEqual(summary["metadata_supplements"]["identifier_correction_records"], 1)
        self.assertFalse(summary["metadata_supplements"]["base_records_modified"])
        self.assertFalse(summary["pilot"][1]["abstract_available"])
        self.assertTrue(summary["pilot"][1]["abstract_supplement_available"])
        self.assertTrue(summary["pilot"][1]["identifier_correction_available"])
        self.assertIsNone(package.reading_queue[1].abstract)
        self.assertEqual(package.reading_queue[1].citing_id, "citing:0-1")
        self.assertEqual((self.handoff / "reading_queue.json").read_bytes(), before)
        locator = paper_locator(package, "target:0", "citing:0-1")
        self.assertEqual(locator["locator_doi"], "10.5555/new")
        self.assertEqual(locator["locator_url"], "https://doi.org/10.5555/new")
        self.assertEqual(locator["original_doi"], "10.5555/0-1")
        self.assertEqual(locator["paper_id"], "paper:0-1")
        self.assertEqual(locator["citing_id"], "citing:0-1")
        self.assertEqual(package.reading_queue[1].external_ids["doi"], "10.5555/0-1")
        self.assertEqual(summary["identifier_corrections"][0], locator)

    def test_source_attachment_survives_reexport_and_produces_actionable_locator(self):
        source = self.root / "source"
        attachment = source / "metadata_supplements.json"
        write_json(attachment, self.supplement_envelope())
        source_before = {path.name: path.read_bytes() for path in source.iterdir()}
        handoff_before = {path.name: path.read_bytes() for path in self.handoff.iterdir()}
        new_output = self.root / "handoff-regenerated"
        summary = export_handoff(source, new_output)
        self.assertIn("metadata_supplements.json", summary["files"])
        self.assertEqual((new_output / "metadata_supplements.json").read_bytes(), attachment.read_bytes())
        package = read_handoff(new_output)
        locator = paper_locator(package, "target:0", "citing:0-1")
        self.assertEqual(locator["locator_doi"], "10.5555/new")
        self.assertEqual(locator["locator_doi_source"], "metadata_supplement")
        self.assertEqual(locator["locator_source_urls"], ["https://example.org/publisher"])
        self.assertIn("not citation-edge or semantic verification", locator["limitation"])
        self.assertEqual([row.model_dump() for row in package.reading_queue], [row.model_dump() for row in self.package.reading_queue])
        self.assertEqual(source_before, {path.name: path.read_bytes() for path in source.iterdir()})
        self.assertEqual(handoff_before, {path.name: path.read_bytes() for path in self.handoff.iterdir()})

    def test_full_summary_exposes_correction_even_outside_lgesql_pilot(self):
        envelope = self.supplement_envelope()
        correction = envelope["data"]["identifier_corrections"][0]
        other = self.template["data"][11]
        correction.update(target_paper_id=other["target_paper_id"], citing_id=other["citing_id"], original_doi="10.5555/1-1")
        envelope["data"]["abstract_supplements"] = []
        write_json(self.handoff / "metadata_supplements.json", envelope)
        summary = handoff_summary(read_handoff(self.handoff))
        self.assertFalse(any(row["identifier_correction_available"] for row in summary["pilot"]))
        self.assertEqual(summary["identifier_corrections"][0]["citing_id"], "citing:1-1")
        self.assertEqual(summary["identifier_corrections"][0]["locator_doi"], "10.5555/new")

    def test_locator_without_supplement_retains_source_doi_and_rejects_unknown_relation(self):
        locator = paper_locator(self.package, "target:0", "citing:0-1")
        self.assertEqual(locator["locator_doi"], "10.5555/0-1")
        self.assertEqual(locator["locator_doi_source"], "source_record")
        self.assertIsNone(locator["corrected_doi"])
        with self.assertRaises(ConsumerError):
            paper_locator(self.package, "target:0", "unknown-citing")

    def test_optional_supplements_reject_wrong_run_outside_queue_and_duplicate_keys(self):
        for mutation in ("run", "abstract_scope", "correction_scope", "duplicate", "shape"):
            with self.subTest(mutation=mutation):
                envelope = self.supplement_envelope()
                if mutation == "run":
                    envelope["run_id"] = "separate-audit-run"
                elif mutation == "abstract_scope":
                    envelope["data"]["abstract_supplements"][0]["citing_id"] = "not-in-reading-queue"
                elif mutation == "correction_scope":
                    envelope["data"]["identifier_corrections"][0]["target_paper_id"] = "not-a-target"
                elif mutation == "duplicate":
                    envelope["data"]["abstract_supplements"] *= 2
                else:
                    envelope["data"]["abstract_supplements"] = {}
                write_json(self.handoff / "metadata_supplements.json", envelope)
                with self.assertRaises(ConsumerError):
                    read_handoff(self.handoff)

    def test_still_missing_supplement_does_not_claim_an_available_abstract(self):
        envelope = self.supplement_envelope()
        envelope["data"]["abstract_supplements"][0]["abstract"] = None
        envelope["data"]["identifier_corrections"] = []
        write_json(self.handoff / "metadata_supplements.json", envelope)
        summary = handoff_summary(read_handoff(self.handoff))
        self.assertTrue(summary["pilot"][1]["metadata_supplement_available"])
        self.assertFalse(summary["pilot"][1]["abstract_supplement_available"])
        self.assertEqual(summary["metadata_supplements"]["abstracts_available"], 0)

    def test_absent_supplements_keep_existing_package_compatible(self):
        summary = handoff_summary(self.package)
        self.assertFalse(summary["metadata_supplements"]["present"])
        self.assertEqual(summary["metadata_supplements"]["abstract_records"], 0)

    def test_queue_count_duplicate_target_scope_and_exact_ids_are_checked(self):
        path = self.handoff / "reading_queue.json"
        original = read_json(path)
        mutations = [
            lambda data: data.pop(),
            lambda data: data.__setitem__(1, copy.deepcopy(data[0])),
            lambda data: data[0].update(target_paper_id="outside-target"),
            lambda data: data[0].update(paper_id=" padded-id "),
            lambda data: data[0].update(citing_id="new-unique-id"),
            lambda data: data[0].update(selected_for_deep_read=False),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(case=index):
                envelope = copy.deepcopy(original)
                mutate(envelope["data"])
                write_json(path, envelope)
                with self.assertRaises(ConsumerError):
                    read_handoff(self.handoff)

    def test_pilot_must_be_exact_original_subset_including_order_and_metadata(self):
        path = self.handoff / "pilot_queue.json"
        original = read_json(path)
        for change in ("missing", "reordered", "different_title", "outside_relation"):
            with self.subTest(change=change):
                envelope = copy.deepcopy(original)
                if change == "missing":
                    envelope["data"].pop()
                elif change == "reordered":
                    envelope["data"].reverse()
                elif change == "different_title":
                    envelope["data"][0]["title"] = "Changed metadata"
                else:
                    envelope["data"][0]["citing_id"] = "outside-queue"
                write_json(path, envelope)
                with self.assertRaises(ConsumerError):
                    read_handoff(self.handoff)

    def test_template_joint_keys_and_source_paper_ids_must_match_queue(self):
        path = self.handoff / "review_template.json"
        for change in ("duplicate", "source_run", "paper_id_scope", "outside"):
            with self.subTest(change=change):
                envelope = copy.deepcopy(self.template)
                if change == "duplicate":
                    envelope["data"][1] = copy.deepcopy(envelope["data"][0])
                elif change == "source_run":
                    envelope["data"][0]["source_run_id"] = "other-run"
                elif change == "paper_id_scope":
                    envelope["data"][0]["paper_id"] = envelope["data"][0]["target_paper_id"]
                else:
                    envelope["data"][0]["citing_id"] = "outside-queue"
                write_json(path, envelope)
                with self.assertRaises(ConsumerError):
                    read_handoff(self.handoff)

    def test_original_empty_template_is_valid_but_nothing_is_reviewed(self):
        result = validate_review_results(self.package, self.handoff / "review_template.json")
        self.assertTrue(result["worksheet_valid"])
        self.assertEqual(result["return_scope"], "full_queue")
        self.assertEqual(result["not_started_relations"], 30)
        self.assertEqual(result["without_check_status"], 30)
        self.assertEqual(result["check_status_counts"]["verified"], 0)
        self.assertFalse(result["all_relations_marked_verified"])
        self.assertFalse(result["formal_evidence_schema_validated"])

    def test_partial_and_empty_returns_are_valid_without_complete_coverage_claim(self):
        for count in (0, 1, 5):
            with self.subTest(count=count):
                result = self.validate_rows(self.template["data"][:count])
                self.assertEqual(result["returned_relations"], count)
                self.assertEqual(result["omitted_relations"], 30 - count)
                self.assertEqual(result["return_scope"], "partial_queue")
                self.assertFalse(result["all_relations_marked_verified"])

    def test_verified_return_retains_scope_and_only_claims_declared_state(self):
        row = mark_verified(self.template["data"][0])
        result = self.validate_rows([row])
        self.assertEqual(result["check_status_counts"]["verified"], 1)
        self.assertEqual(result["omitted_relations"], 29)
        self.assertFalse(result["all_relations_marked_verified"])
        self.assertIn("not quotation fidelity", result["limitation"])
        self.assertIn("target_paper_id", result["mapping"])

    def test_verified_requires_identified_quote_version_scope_source_and_evidence_id(self):
        valid = mark_verified(self.template["data"][0])
        for field in ("quote", "version", "check_scope", "url", "evidence_id"):
            for value in (None, "   "):
                with self.subTest(field=field, value=value):
                    row = {**valid, field: value}
                    with self.assertRaises(ConsumerError):
                        self.validate_rows([row])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**valid, "url": "file:///not-an-online-source"}])

    def test_pdf_pages_are_one_based_and_printed_page_is_not_pdf_position(self):
        valid = mark_verified(self.template["data"][0])
        for value in (0, -1, True, 1.5, "2"):
            with self.subTest(page=value), self.assertRaises(ConsumerError):
                self.validate_rows([{**valid, "pdf_page": value}])
        self.assertTrue(self.validate_rows([{**valid, "pdf_page": None, "section": "Methods"}])["worksheet_valid"])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**valid, "pdf_page": None, "section": None, "printed_page": "123"}])

    def test_enums_and_unknown_null_semantics_are_enforced(self):
        valid = mark_verified(self.template["data"][0])
        for labels in ([], ["positive"], ["method_use", "method_use"], ["METHOD_USE"]):
            with self.subTest(labels=labels), self.assertRaises(ConsumerError):
                self.validate_rows([{**valid, "labels": labels}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**valid, "check_status": "not_started"}])
        for reason in (None, ""):
            with self.subTest(reason=reason), self.assertRaises(ConsumerError):
                self.validate_rows([{**self.template["data"][0], "unknown_reason": reason}])

    def test_unstarted_rows_cannot_contain_completed_judgments_or_evidence(self):
        original = self.template["data"][0]
        for field, value in (("check_status", "verified"), ("labels", ["background"]), ("quote", "Pretended quote"),
                             ("evidence_id", "invented"), ("include_in_main", False), ("relation_verified", True)):
            with self.subTest(field=field), self.assertRaises(ConsumerError):
                self.validate_rows([{**original, field: value}])

    def test_fulltext_failure_remains_unknown_with_reason(self):
        row = {**self.template["data"][0], "status": "attempted", "check_status": "full_text_unavailable",
               "full_text_status": "unavailable", "unknown_reason": "Synthetic test access failure"}
        result = self.validate_rows([row])
        self.assertEqual(result["check_status_counts"]["full_text_unavailable"], 1)
        self.assertEqual(result["check_status_counts"]["verified"], 0)
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**row, "labels": ["limitation"]}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**row, "unknown_reason": None}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**mark_verified(self.template["data"][0]), "full_text_status": "unavailable"}])

    def test_include_in_main_requires_reason_and_nonempty_known_labels(self):
        valid = mark_verified(self.template["data"][0])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**valid, "inclusion_reason": None}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**valid, "labels": None, "unknown_reason": "Unknown purpose"}])

    def test_failed_checks_cannot_claim_positive_main_evidence_or_determined_labels(self):
        original = self.template["data"][0]
        for status in ("full_text_unavailable", "parse_failed", "citation_not_located"):
            contradictory = {**original, "status": "attempted", "check_status": status,
                             "labels": ["positive_appraisal"], "relation_verified": False,
                             "include_in_main": True, "inclusion_reason": "Unsupported main inclusion"}
            with self.subTest(status=status, case="main_false_positive"), self.assertRaises(ConsumerError):
                self.validate_rows([contradictory])
            with self.subTest(status=status, case="determined_labels"), self.assertRaises(ConsumerError):
                self.validate_rows([{**contradictory, "include_in_main": False}])
            unknown = {**contradictory, "labels": None, "include_in_main": False,
                       "inclusion_reason": None, "unknown_reason": "Synthetic failed attempt"}
            with self.subTest(status=status, case="explicit_unknown"):
                self.assertTrue(self.validate_rows([unknown])["worksheet_valid"])
            with self.subTest(status=status, case="missing_reason"), self.assertRaises(ConsumerError):
                self.validate_rows([{**unknown, "unknown_reason": None}])

    def test_partial_main_inclusion_needs_verified_relation_and_complete_evidence(self):
        partial = {**mark_verified(self.template["data"][0]), "check_status": "partial",
                   "inclusion_reason": "Synthetic local evidence supports inclusion; other sections remain unread"}
        self.assertTrue(self.validate_rows([partial])["worksheet_valid"])
        for relation in (None, False):
            with self.subTest(relation=relation), self.assertRaises(ConsumerError):
                self.validate_rows([{**partial, "relation_verified": relation}])
        for field in ("evidence_id", "quote", "version", "check_scope", "url"):
            with self.subTest(field=field), self.assertRaises(ConsumerError):
                self.validate_rows([{**partial, field: None}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**partial, "pdf_page": None, "section": None}])
        with self.assertRaises(ConsumerError):
            self.validate_rows([{**partial, "url": "file:///unsupported-source"}])

    def test_budget_stop_keeps_existing_labels_but_cannot_claim_main_inclusion(self):
        row = {**mark_verified(self.template["data"][0]), "check_status": "budget_stopped"}
        with self.assertRaises(ConsumerError):
            self.validate_rows([row])
        self.assertTrue(self.validate_rows([{**row, "include_in_main": False, "inclusion_reason": None}])["worksheet_valid"])

    def test_negative_relation_cannot_enter_main_but_verified_nonmain_is_not_semantically_rejudged(self):
        row = {**mark_verified(self.template["data"][0]), "relation_verified": False}
        with self.assertRaises(ConsumerError):
            self.validate_rows([row])
        self.assertTrue(self.validate_rows([{**row, "include_in_main": False, "inclusion_reason": None}])["worksheet_valid"])

    def test_duplicate_relation_or_evidence_id_is_rejected(self):
        first, second = self.template["data"][:2]
        with self.assertRaises(ConsumerError):
            self.validate_rows([first, first])
        with self.assertRaises(ConsumerError):
            self.validate_rows([mark_verified(first), mark_verified(second)])

    def test_cross_target_shared_citing_id_is_allowed_with_distinct_relation_and_evidence(self):
        shared = [row for row in self.template["data"] if row["citing_id"] == "citing:shared"]
        rows = [mark_verified(row, evidence_id=f"test-evidence-{i}") for i, row in enumerate(shared)]
        result = self.validate_rows(rows)
        self.assertEqual(result["returned_relations"], 2)
        self.assertEqual(result["check_status_counts"]["verified"], 2)

    def test_wrong_run_queue_outside_or_target_paper_mapped_into_source_id_is_rejected(self):
        original = self.template["data"][0]
        with self.assertRaises(ConsumerError):
            self.validate_rows([original], run_id="wrong-run")
        for field, value in (("source_run_id", "wrong-run"), ("target_paper_id", "outside-target"),
                             ("citing_id", "outside-citing"), ("paper_id", original["target_paper_id"]),
                             ("chronology_check_required", True)):
            with self.subTest(field=field), self.assertRaises(ConsumerError):
                self.validate_rows([{**original, field: value}])

    def test_worksheet_schema_rejects_missing_or_unrecognized_fields(self):
        original = self.template["data"][0]
        missing = dict(original)
        missing.pop("check_scope")
        for row in (missing, {**original, "semantic_precision": 1.0}):
            with self.assertRaises(ConsumerError):
                self.validate_rows([row])

    def test_all_marked_verified_still_does_not_validate_formal_schema_or_semantics(self):
        rows = [mark_verified(row, evidence_id=f"synthetic-{i}") for i, row in enumerate(self.template["data"])]
        result = self.validate_rows(rows)
        self.assertTrue(result["all_relations_marked_verified"])
        self.assertFalse(result["formal_evidence_schema_validated"])
        self.assertIn("declared state only", result["limitation"])

    def test_both_scripts_read_actual_local_package_and_return_machine_readable_results(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        for name, argv, expected_key in (
            ("read_handoff", ["--handoff", str(self.handoff)], "pilot_relations"),
            ("validate_review_results", ["--handoff", str(self.handoff), "--results", str(self.handoff / "review_template.json")], "not_started_relations"),
        ):
            with self.subTest(script=name):
                spec = importlib.util.spec_from_file_location(f"consumer_test_{name}", scripts / f"{name}.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(module.main(argv), 0)
                self.assertIn(expected_key, json.loads(output.getvalue()))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(module.main(["--handoff", str(self.root / "missing"), *([] if name == "read_handoff" else ["--results", str(self.results)])]), 2)


if __name__ == "__main__":
    unittest.main()
