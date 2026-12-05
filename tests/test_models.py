"""Contract checks for honest unknowns, aware timestamps and closed schemas."""

import unittest
from datetime import datetime, timezone

from pydantic import ValidationError

from scholar_a.models import Author, CitingPaper, Envelope, Paper, Provenance, Scholar


class ModelTests(unittest.TestCase):
    def test_missing_optional_metadata_stays_unknown(self):
        paper = Paper(paper_id="oa:W1", title="A paper")
        self.assertIsNone(paper.year)
        self.assertIsNone(paper.cited_by_count)
        self.assertIsNone(paper.abstract)
        self.assertIsNone(paper.publication_date_precision)
        self.assertEqual(paper.authors, [])
        self.assertEqual(paper.model_dump()["cited_by_count"], None)

    def test_mutable_defaults_are_independent(self):
        first = Paper(paper_id="one", title="First")
        second = Paper(paper_id="two", title="Second")
        first.external_ids["doi"] = "10.1234/example"
        first.authors.append(Author(name="Lu Chen"))
        self.assertEqual(second.external_ids, {})
        self.assertEqual(second.authors, [])

    def test_unknown_fields_are_rejected_in_nested_payload(self):
        with self.assertRaises(ValidationError):
            Paper(paper_id="one", title="Title", impact="positive")
        with self.assertRaises(ValidationError):
            Envelope[list[Paper]].model_validate({
                "run_id": "run", "created_at": "2026-12-05T00:00:00Z",
                "data": [{"paper_id": "one", "title": "Title", "authors": [{"name": "A", "famous": True}]}],
            })

    def test_aware_timestamps_and_schema_version(self):
        valid = Envelope[list[Paper]](run_id="run", created_at=datetime.now(timezone.utc), data=[])
        self.assertEqual(valid.schema_version, "0.1")
        self.assertEqual(Envelope[list[Paper]].model_validate_json(valid.model_dump_json()), valid)
        with self.assertRaises(ValidationError):
            Envelope[list[Paper]](run_id="run", created_at=datetime(2026, 12, 5), data=[])
        with self.assertRaises(ValidationError):
            Envelope[list[Paper]](schema_version="9", run_id="run", created_at=datetime.now(timezone.utc), data=[])
        with self.assertRaises(ValidationError):
            Provenance(source="OpenAlex", url="https://openalex.org/W1", retrieved_at="2026-12-05T00:00:00")

    def test_invalid_required_values_fail(self):
        with self.assertRaises(ValidationError):
            Paper(paper_id="one", title="   ")
        with self.assertRaises(ValidationError):
            Paper(paper_id="one", title="Title", cited_by_count=-1)
        with self.assertRaises(ValidationError):
            Scholar(author_id="a", name="N", institution="I", homepage="https://example.org", identity_status="assumed")

    def test_citation_relation_is_explicit(self):
        with self.assertRaises(ValidationError):
            CitingPaper(paper_id="p", title="T", citing_id="c", target_paper_id="t")
        paper = CitingPaper(paper_id="p", title="T", citing_id="c", target_paper_id="t", relation_status="needs_verification")
        self.assertFalse(paper.candidate_selected)
        self.assertFalse(paper.selected_for_deep_read)


if __name__ == "__main__":
    unittest.main()
