"""Model and enum contracts for the B evidence/process outputs."""

import unittest
from datetime import UTC, datetime

from pydantic import ValidationError

from scholar_b.enums import CITATION_LABELS, CHECK_STATUSES
from scholar_b.models import CiterIdentity, Evidence, EvidencePosition, HonorRecord, ProcessStep, Envelope
from scholar_a.handoff import _CHECK_STATUSES, _REVIEW_LABELS


class EnumContractTests(unittest.TestCase):
    def test_agreed_enums_do_not_drift_from_member_a(self):
        # B's formal model re-declares the shared enums; they must stay identical
        # to the worksheet enums consumed by member A.
        self.assertEqual(tuple(CHECK_STATUSES), tuple(_CHECK_STATUSES))
        self.assertEqual(tuple(CITATION_LABELS), tuple(_REVIEW_LABELS))


class EvidenceTests(unittest.TestCase):
    def _example(self):
        identity = CiterIdentity(author_names=["Alice Author"], institutions=["Some University"])
        return Evidence(
            paper_id="doi:target", citing_id="doi:citing", source_paper_id="doi:source",
            source_run_id="run-1",
            check_status="partial", relation_verified=True, labels=["method_use"],
            evidence_id="E01", quote="we adopt Target to build our system",
            context_summary="The authors adopt the target method.",
            position=EvidencePosition(pdf_page=3, section="methods"),
            version="arXiv 2401.00001 PDF", check_scope="citation_sentence",
            source_url="https://arxiv.org/pdf/2401.00001", citer_identity=identity,
            author_overlap="no_overlap_confirmed",
        )

    def test_unknown_labels_require_reason_only_when_attempted(self):
        # Un-attempted rows may keep labels and unknown_reason both null.
        idle = Evidence(paper_id="t", citing_id="c", source_paper_id="s", source_run_id="r")
        self.assertIsNone(idle.check_status)
        self.assertIsNone(idle.labels)
        self.assertIsNone(idle.unknown_reason)
        with self.assertRaises(ValidationError):
            Evidence(paper_id="t", citing_id="c", source_paper_id="s", source_run_id="r",
                    check_status="full_text_unavailable", labels=None)

    def test_labels_must_be_unique_agreed_values(self):
        for labels in ([], ["positive"], ["method_use", "method_use"], ["METHOD_USE"]):
            with self.subTest(labels=labels), self.assertRaises(ValidationError):
                Evidence(paper_id="t", citing_id="c", source_paper_id="s", source_run_id="r",
                         check_status="partial", relation_verified=True, labels=labels,
                         evidence_id="E01", quote="q", version="v", check_scope="citation_sentence",
                         source_url="https://example.org/x.pdf", position=EvidencePosition(pdf_page=1))

    def test_verified_requires_relation_and_complete_evidence(self):
        base = self._example()
        self.assertEqual(base.check_status, "partial")
        with self.assertRaises(ValidationError):
            base.with_updates(check_status="verified", relation_verified=False)
        for field in ("evidence_id", "quote", "version", "check_scope", "source_url"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                base.with_updates(**{field: None})
        with self.assertRaises(ValidationError):
            base.with_updates(position=EvidencePosition())

    def test_failed_checks_cannot_claim_labels_or_main_inclusion(self):
        base = self._example()
        for status in ("full_text_unavailable", "parse_failed", "citation_not_located"):
            # Keeping a label on a failed check is contradictory.
            with self.subTest(status=status), self.assertRaises(ValidationError):
                base.with_updates(check_status=status, relation_verified=False,
                                  evidence_id=None, unknown_reason="failure")
            # A failed check with a label is contradictory too.
            with self.assertRaises(ValidationError):
                base.with_updates(check_status=status, relation_verified=False,
                                  evidence_id=None, unknown_reason="failure", labels=["limitation"])

    def test_include_in_main_requires_reason_and_verified_relation(self):
        base = self._example()
        with self.assertRaises(ValidationError):
            base.with_updates(include_in_main=True, inclusion_reason=None)
        self.assertEqual(base.with_updates(include_in_main=True, inclusion_reason="reason").include_in_main, True)

    def test_evidence_id_only_on_determined_records(self):
        with self.assertRaises(ValidationError):
            Evidence(paper_id="t", citing_id="c", source_paper_id="s", source_run_id="r",
                     check_status=None, evidence_id="E01", unknown_reason="Not reviewed", labels=None)

    def test_honor_requires_official_source_and_year(self):
        with self.assertRaises(ValidationError):
            HonorRecord(title="ACL Fellow", organization="ACL", verified=True)
        self.assertTrue(HonorRecord(title="ACL Fellow", organization="ACL", year=2021,
                                    verified=True, evidence_url="https://example.org/list").verified)

    def test_envelope_round_trip(self):
        envelope = Envelope[list[Evidence]](run_id="run", created_at=datetime.now(UTC), data=[self._example()])
        self.assertEqual(envelope.run_id, "run")
        self.assertEqual(Envelope[list[Evidence]].model_validate_json(envelope.model_dump_json()).data[0].evidence_id, "E01")


class ProcessStepTests(unittest.TestCase):
    def test_step_requires_traceability_fields(self):
        step = ProcessStep(step_id="S001", timestamp=datetime.now(UTC), trigger="retrieval_failed",
                           action="fetch_alternate_version", decision="try_alternate_version",
                           reason="not_pdf")
        self.assertEqual(step.step_id, "S001")
        for field in ("step_id", "trigger", "action", "decision", "reason"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                step.with_updates(**{field: "   "})


if __name__ == "__main__":
    unittest.main()
