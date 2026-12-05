"""Offline pipeline regressions: correct targets, honest failures and bounded handoff."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from scholar_a.http import SourceError
from scholar_a.models import Author, Paper, Scholar
from scholar_a.pipeline import Pipeline


LGESQL = "10.18653/v1/2021.acl-long.198"
STATENET = "10.18653/v1/d18-1299"
SCHEMA_GUIDED = "10.1609/aaai.v34i05.6250"
SHADOWGNN = "10.18653/v1/2021.naacl-main.441"


class OfflineClient:
    """No real HTTP client is constructed; any unintended request fails the test."""

    def __init__(self):
        self.request_count = 0
        self.cache_hits = 0
        self.events = []

    def get_json(self, *args, **kwargs):
        raise AssertionError("A pipeline unit test attempted an unmocked network request")


def config():
    return {
        "name": "Lu Chen", "institution": "Shanghai Jiao Tong University",
        "homepage": "https://coai-sjtu.github.io/", "scholar_id": "Fb3jWaYAAAAJ",
        "cutoff_date": "2026-12-05", "representative_limit": 4,
        "representative_dois": [LGESQL, STATENET, SCHEMA_GUIDED, SHADOWGNN],
        "candidate_limit": 20, "deep_read_limit": 10, "total_deep_read_limit": 30,
        "deep_read_limits": {LGESQL: 10, STATENET: 10, SCHEMA_GUIDED: 5, SHADOWGNN: 5},
        "max_requests": 80, "max_seconds": 600, "max_author_pages": 30,
        "anchors": [
            {"doi": LGESQL, "title": "LGESQL", "contribution": "Text-to-SQL", "aliases": []},
            {"doi": STATENET, "title": "Towards Universal Dialogue State Tracking",
             "contribution": "Dialogue state tracking", "aliases": []},
        ],
    }


def target(doi=LGESQL, *, number=1, year=2021, title="LGESQL: Line Graph Enhanced Text-to-SQL"):
    return Paper(
        paper_id=f"doi:{doi}", title=title, year=year,
        external_ids={"doi": doi, "openalex": f"W{number}", "semantic_scholar": f"s2-target-{number}"},
        authors=[Author(name="Lu Chen"), Author(name="Kai Yu")],
        full_text_candidates=[f"https://example.org/target-{number}.pdf"],
    )


def oa_paper(number, *, year=2023, title=None, referenced="W1"):
    return {
        "id": f"https://openalex.org/W{1000 + number}",
        "doi": f"https://doi.org/10.5555/citing-{number}",
        "title": title or f"Citing paper {number}", "publication_year": year,
        "authorships": [{"author": {"id": "https://openalex.org/A99", "display_name": "Other Researcher"}}],
        "referenced_works": [f"https://openalex.org/{referenced}"],
        "primary_location": {"is_oa": True, "pdf_url": f"https://example.org/citing-{number}.pdf"},
    }


def s2_paper(number, *, year=2023, title=None):
    return {
        "paperId": f"s2-citing-{number}", "title": title or f"Citing paper {number}", "year": year,
        "externalIds": {"DOI": f"10.5555/citing-{number}"},
        "authors": [{"authorId": "99", "name": "Other Researcher"}],
        "openAccessPdf": {"url": f"https://example.org/citing-{number}.pdf"},
    }


def verified_scholar():
    return Scholar(
        author_id="local:chen-lu-sjtu", name="Lu Chen", institution="Shanghai Jiao Tong University",
        homepage="https://coai-sjtu.github.io/", orcid="0000-0001-8687-4806", identity_status="verified",
    )


class PipelineTests(unittest.TestCase):
    def make_pipeline(self, *, strategy="enhanced", mode="full", settings=None, output=None):
        pipeline = Pipeline(settings or config(), OfflineClient(), output or Path("unused-offline-test"),
                            mode=mode, strategy=strategy)
        pipeline.oa = Mock()
        pipeline.oa.work.return_value = {}
        pipeline.oa.citing_works.return_value = {"results": [], "complete": True, "total": 0}
        pipeline.oa.search_works.return_value = {"results": [], "complete": True, "total": 0}
        pipeline.s2 = Mock()
        pipeline.s2.paper.return_value = {}
        pipeline.s2.citations.return_value = {"data": [], "next": None}
        return pipeline

    def test_mismatched_openalex_resolution_cannot_attach_another_papers_citations(self):
        pipeline = self.make_pipeline(strategy="baseline")
        expected = target()
        expected.external_ids = {"doi": LGESQL}
        wrong = oa_paper(90, title="An unrelated resolved paper")
        pipeline.oa.work.return_value = wrong
        pipeline.oa.citing_works.return_value = {"results": [oa_paper(91, referenced="W1090")]}

        rows = pipeline.citations(expected)

        self.assertEqual(rows, [])
        pipeline.oa.citing_works.assert_not_called()
        self.assertTrue(pipeline.issues)

    def test_mismatched_semantic_scholar_resolution_is_not_used(self):
        pipeline = self.make_pipeline()
        expected = target()
        expected.external_ids.pop("semantic_scholar")
        pipeline.s2.paper.return_value = s2_paper(90, title="An unrelated resolved paper")
        pipeline.s2.citations.return_value = {"data": [{"citingPaper": s2_paper(91)}]}

        rows = pipeline.citations(expected)

        self.assertEqual(rows, [])
        pipeline.s2.citations.assert_not_called()
        self.assertTrue(pipeline.issues)

    def test_pilot_does_not_silently_replace_missing_lgesql_with_statenet(self):
        with tempfile.TemporaryDirectory() as folder:
            pipeline = self.make_pipeline(mode="pilot", output=Path(folder) / "run")
            state = target(STATENET, number=2, year=2018, title="Towards Universal Dialogue State Tracking")
            pipeline.anchors_and_identity = Mock(return_value=(verified_scholar(), [state]))
            pipeline.citations = Mock(return_value=[])

            manifest = pipeline.run()

            pipeline.citations.assert_not_called()
            self.assertEqual(manifest["representatives"], 0)
            self.assertEqual(manifest["status"], "partial")
            representatives = json.loads((pipeline.output_dir / "representative_papers.json").read_text(encoding="utf-8"))
            self.assertEqual(representatives["data"], [])

    def test_malformed_nested_author_does_not_discard_the_successful_source(self):
        pipeline = self.make_pipeline()
        pipeline.oa.citing_works.return_value = {"results": [oa_paper(1)]}
        malformed = s2_paper(2)
        malformed["authors"] = [None]
        pipeline.s2.citations.return_value = {"data": [{"citingPaper": malformed}]}

        rows = pipeline.citations(target())

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].external_ids["doi"], "10.5555/citing-1")
        self.assertTrue(any(item.get("reason") == "invalid_metadata" for item in pipeline.issues))

    def test_title_query_needs_an_actual_incoming_reference(self):
        settings = config()
        settings["anchors"][0]["aliases"] = ["LGESQL"]
        pipeline = self.make_pipeline(settings=settings)
        title_only = oa_paper(1, title="LGESQL appears only in this title", referenced="W999")
        real_reference = oa_paper(2, title="A different paper with the actual reference", referenced="W1")
        pipeline.oa.search_works.return_value = {"results": [title_only, real_reference]}

        rows = {row.external_ids["doi"]: row for row in pipeline.citations(target())}

        self.assertEqual(rows["10.5555/citing-1"].relation_status, "needs_verification")
        self.assertFalse(rows["10.5555/citing-1"].selected_for_deep_read)
        self.assertEqual(rows["10.5555/citing-2"].relation_status, "database_confirmed")

    def test_semantic_scholar_failure_keeps_openalex_candidates_and_failure_record(self):
        pipeline = self.make_pipeline()
        pipeline.oa.citing_works.return_value = {"results": [oa_paper(1)]}
        pipeline.s2.citations.side_effect = SourceError("Public endpoint rate limited", code="rate_limited", status_code=429)

        rows = pipeline.citations(target())

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].relation_status, "database_confirmed")
        self.assertTrue(rows[0].candidate_selected)
        self.assertTrue(any(item.get("reason") == "rate_limited" for item in pipeline.issues))
        failed = [op for op in pipeline.operations if op.get("status") == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["error_code"], "rate_limited")
        self.assertTrue(any(record["response"].get("results") for record in pipeline.raw.values()))

    def test_earlier_document_is_unknown_relation_not_ready_for_deep_read(self):
        pipeline = self.make_pipeline(strategy="baseline")
        pipeline.oa.citing_works.return_value = {"results": [oa_paper(1, year=2019)]}

        rows = pipeline.citations(target(year=2021))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].chronological_order, "earlier")
        self.assertEqual(rows[0].relation_status, "needs_verification")
        self.assertFalse(rows[0].selected_for_deep_read)
        self.assertTrue(any(item.get("reason") == "citation_date_conflict" for item in pipeline.issues))

    def test_sources_are_deduplicated_before_the_shared_twenty_candidate_cap(self):
        pipeline = self.make_pipeline()
        pipeline.oa.citing_works.return_value = {"results": [oa_paper(i) for i in range(20)]}
        pipeline.s2.citations.return_value = {"data": [{"citingPaper": s2_paper(i)} for i in range(10, 30)]}

        expected = target()
        rows = pipeline.citations(expected)

        self.assertEqual(len(rows), 30)
        self.assertEqual(len({row.external_ids["doi"] for row in rows}), 30)
        self.assertEqual(sum(row.candidate_selected for row in rows), 20)
        self.assertEqual(sum(row.selected_for_deep_read for row in rows), 10)
        shared = next(row for row in rows if row.external_ids["doi"] == "10.5555/citing-10")
        self.assertEqual({source.source for source in shared.sources}, {"openalex", "semantic_scholar"})
        self.assertEqual(pipeline.coverage[expected.paper_id]["unique_relations"], 30)
        self.assertEqual(pipeline.coverage[expected.paper_id]["candidate_selected"], 20)

    def test_four_confirmed_representatives_have_ten_ten_five_five_slots_and_total_thirty(self):
        papers = [
            target(),
            target(STATENET, number=2, year=2018, title="Towards Universal Dialogue State Tracking"),
            target(SCHEMA_GUIDED, number=3, year=2020,
                   title="Schema-Guided Multi-Domain Dialogue State Tracking with Graph Attention Neural Networks"),
            target(SHADOWGNN, number=4, year=2021, title="ShadowGNN: Graph Projection Neural Network for Text-to-SQL Parser"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            pipeline = self.make_pipeline(strategy="baseline", output=Path(folder) / "run")
            pipeline.anchors_and_identity = Mock(return_value=(verified_scholar(), copy.deepcopy(papers[:2])))
            pipeline.publications = Mock(return_value=copy.deepcopy(papers))
            pipeline.oa.citing_works.side_effect = lambda work_id, limit: {
                "results": [oa_paper(i, referenced=work_id) for i in range(20)],
                "complete": False, "reason": "limit_reached", "total": 100,
            }

            manifest = pipeline.run()
            citing = json.loads((pipeline.output_dir / "citing_papers.json").read_text(encoding="utf-8"))["data"]

            self.assertEqual(manifest["representatives"], 4)
            self.assertEqual(manifest["candidate_selected"], 80)
            self.assertEqual(manifest["selected_for_deep_read"], 30)
            self.assertEqual(manifest["total_deep_read_limit"], 30)
            self.assertEqual(
                [sum(row["selected_for_deep_read"] for row in citing[f"doi:{doi}"])
                 for doi in (LGESQL, STATENET, SCHEMA_GUIDED, SHADOWGNN)],
                [10, 10, 5, 5],
            )
            self.assertEqual(manifest["llm_calls"], 0)


if __name__ == "__main__":
    unittest.main()
