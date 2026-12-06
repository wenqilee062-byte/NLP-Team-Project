"""Offline refinement regressions: preserve delivery choices and audit every edit."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from scholar_a.http import SourceError
from scholar_a.models import CitingPaper, Paper, Provenance, Scholar
from scholar_a.pipeline import write_envelope
from scholar_a.refine import merge_metadata, refine_run


STAMP = datetime(2026, 12, 6, tzinfo=UTC)


class OfflineClient:
    offline = True

    def __init__(self):
        self.request_count = 0
        self.cache_hits = 0
        self.events = []

    def get_json(self, *args, **kwargs):
        raise AssertionError("Refinement test attempted an unmocked network request")


def settings():
    return {"cutoff_date": "2026-12-05", "max_requests": 10, "max_seconds": 60}


def base_paper(*, target=0, number=0, ids=None):
    return CitingPaper(
        paper_id=f"stable-paper-{target}-{number}", citing_id=f"stable-citing-{target}-{number}",
        target_paper_id=f"doi:10.5555/target-{target}", title=f"Citing paper {target} {number}",
        external_ids=ids if ids is not None else {"doi": f"10.5555/citing-{target}-{number}"},
        year=2021, publication_date="2021", publication_date_precision="year",
        relation_status="database_confirmed", chronological_order="same_year_order_unknown",
        candidate_selected=number < 20, selected_for_deep_read=number < (10 if target < 2 else 5),
    )


def supplement(base, **overrides):
    data = {
        "paper_id": "supplement-local-id", "title": base.title, "year": base.year,
        "external_ids": dict(base.external_ids),
        "sources": [Provenance(source="openalex", url="https://api.openalex.org/works/W999", retrieved_at=STAMP)],
    }
    data.update(overrides)
    return Paper(**data)


def raw_supplement(base, **overrides):
    data = {
        "id": "https://openalex.org/W999", "title": base.title,
        "doi": "https://doi.org/" + base.external_ids["doi"],
        "publication_year": base.year, "publication_date": "2021-11-01",
        "publication_date_precision": "day", "authorships": [],
        "abstract_inverted_index": {"Supplementary": [0], "abstract": [1]},
        "primary_location": {"is_oa": True, "pdf_url": "https://example.org/new.pdf"},
    }
    data.update(overrides)
    return data


def load_data(path):
    return json.loads(path.read_text(encoding="utf-8"))["data"]


def queue_signature(groups):
    return [
        (target, row["paper_id"], row["citing_id"], row["target_paper_id"], row["candidate_selected"], row["selected_for_deep_read"], row["relation_status"])
        for target, rows in groups.items() for row in rows
    ]


def write_source(folder):
    folder.mkdir()
    scholar = Scholar(author_id="lu-chen-sjtu", name="Lu Chen", institution="Shanghai Jiao Tong University",
                      homepage="https://coai-sjtu.github.io/", identity_status="verified")
    targets = [Paper(paper_id=f"doi:10.5555/target-{i}", title=f"Target {i}", year=2021,
                     publication_date="2021", publication_date_precision="year", external_ids={"doi": f"10.5555/target-{i}"}) for i in range(4)]
    groups = {target.paper_id: [base_paper(target=i, number=j) for j in range(21)] for i, target in enumerate(targets)}
    outputs = {
        "scholar": scholar, "representative_papers": targets, "citing_papers": groups,
        "manifest": {"run_role": "delivery", "cutoff_date": "2026-12-05", "status": "complete"},
        "coverage": {target.paper_id: {"candidate_selected": 20, "chronology_unresolved": 21} for target in targets},
        "publication_records": targets,
        "review_queue": [{"reason": "original_issue"}],
    }
    for name, data in outputs.items():
        write_envelope(folder / f"{name}.json", data, "source-run", STAMP)
    return groups


class MergeMetadataTests(unittest.TestCase):
    def test_exact_doi_openalex_and_arxiv_can_match_without_title_guessing(self):
        for namespace, value in (("doi", "10.5555/matched"), ("openalex", "W999"), ("arxiv", "2109.05093")):
            with self.subTest(namespace=namespace):
                base = base_paper(ids={namespace: value})
                extra = supplement(base, title="Different indexing title", abstract="New abstract")
                merged, changed = merge_metadata(base, extra)
                self.assertEqual(merged.abstract, "New abstract")
                self.assertIn("abstract", changed)
                self.assertEqual(merged.paper_id, base.paper_id)
                self.assertEqual(merged.citing_id, base.citing_id)
                self.assertEqual(merged.title, base.title)

    def test_equal_titles_without_matching_identifier_are_rejected(self):
        base = base_paper()
        extra = supplement(base, external_ids={"doi": "10.5555/unrelated"}, abstract="Must not copy")
        with self.assertRaises(ValueError):
            merge_metadata(base, extra)
        self.assertIsNone(base.abstract)

    def test_shared_openalex_cannot_override_conflicting_publisher_doi(self):
        base = base_paper(ids={"doi": "10.5555/one", "openalex": "W999"})
        extra = supplement(base, external_ids={"doi": "10.5555/two", "openalex": "W999"}, abstract="Wrong work")
        with self.assertRaises(ValueError):
            merge_metadata(base, extra)

    def test_abstract_fill_and_fulltext_union_keep_existing_metadata(self):
        base = base_paper()
        base.abstract = "Existing abstract"
        base.full_text_candidates = ["https://example.org/original.pdf"]
        extra = supplement(base, abstract="Replacement must not overwrite", full_text_candidates=[
            "https://example.org/original.pdf", "https://example.org/new.pdf"])
        before = base.model_dump()
        merged, changed = merge_metadata(base, extra)
        self.assertEqual(merged.abstract, "Existing abstract")
        self.assertEqual(merged.full_text_candidates, ["https://example.org/original.pdf", "https://example.org/new.pdf"])
        self.assertEqual(changed, ["full_text_candidates"])
        self.assertEqual(base.model_dump(), before)

    def test_empty_abstract_is_a_fillable_gap(self):
        base = base_paper()
        base.abstract = ""
        merged, changed = merge_metadata(base, supplement(base, abstract="Filled abstract"))
        self.assertEqual(merged.abstract, "Filled abstract")
        self.assertIn("abstract", changed)

    def test_date_upgrade_requires_same_doi_known_year_and_consistent_date(self):
        for case in ("different_year", "no_publisher_doi", "both_years_unknown", "date_year_conflict"):
            with self.subTest(case=case):
                base = base_paper()
                extra = supplement(base, publication_date="2021-11-01", publication_date_precision="day")
                if case == "different_year":
                    extra.year = 2022
                    extra.publication_date = "2022-11-01"
                elif case == "no_publisher_doi":
                    base.external_ids = extra.external_ids = {"openalex": "W999"}
                elif case == "both_years_unknown":
                    base.year = extra.year = None
                else:
                    extra.publication_date = "2022-11-01"
                merged, _ = merge_metadata(base, extra)
                self.assertEqual(merged.publication_date, base.publication_date)
                self.assertEqual(merged.publication_date_precision, base.publication_date_precision)

    def test_date_upgrade_does_not_lower_existing_precision(self):
        base = base_paper()
        base.publication_date, base.publication_date_precision = "2021-11-01", "day"
        extra = supplement(base, publication_date="2021-11", publication_date_precision="month")
        merged, _ = merge_metadata(base, extra)
        self.assertEqual(merged.publication_date, "2021-11-01")
        self.assertEqual(merged.publication_date_precision, "day")

    def test_identifier_only_addition_has_change_record_and_provenance(self):
        base = base_paper()
        extra = supplement(base, external_ids={**base.external_ids, "openalex": "W999"})
        merged, changed = merge_metadata(base, extra)
        self.assertEqual(merged.external_ids["openalex"], "W999")
        self.assertIn("external_ids", changed)
        self.assertIn(extra.sources[0], merged.sources)


class RefineRunTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source, self.output = self.root / "source", self.root / "refined"
        self.groups = write_source(self.source)
        self.client = OfflineClient()

    def run_refinement(self, response=None, *, error=None, chronology=None):
        with patch("scholar_a.sources.OpenAlexSource.batch_works") as batch:
            batch.return_value = response if response is not None else {"results": [], "complete": True}
            batch.side_effect = error
            manifest = refine_run(self.source, self.output, settings(), self.client, chronology)
        return manifest, batch

    def first(self):
        return next(iter(self.groups.values()))[0]

    def test_eighty_thirty_queue_identity_order_flags_and_relations_stay_fixed(self):
        before = load_data(self.source / "citing_papers.json")
        manifest, batch = self.run_refinement({"results": [raw_supplement(self.first())], "complete": True})
        after = load_data(self.output / "citing_papers.json")
        self.assertEqual(queue_signature(after), queue_signature(before))
        rows = [row for group in after.values() for row in group]
        self.assertEqual(sum(row["candidate_selected"] for row in rows), 80)
        self.assertEqual(sum(row["selected_for_deep_read"] for row in rows), 30)
        self.assertTrue(load_data(self.output / "quality.json")["queue_preserved"])
        self.assertEqual(manifest["network_attempts"], 0)
        self.assertEqual(manifest["llm_calls"], 0)
        batch.assert_called_once()
        first_thirty = batch.call_args.args[0][:30]
        self.assertEqual(first_thirty, [row.external_ids["doi"] for group in self.groups.values() for row in group if row.selected_for_deep_read])
        self.assertEqual(load_data(self.source / "citing_papers.json"), before)

    def test_date_and_identifier_changes_have_complete_before_after_values(self):
        self.run_refinement({"results": [raw_supplement(self.first())], "complete": True})
        changes = load_data(self.output / "metadata_changes.json")
        self.assertEqual(len(changes), 1)
        change = changes[0]
        self.assertIn("publication_date", change["changed_fields"])
        self.assertEqual(change["before"]["publication_date"], "2021")
        self.assertEqual(change["after"]["publication_date"], "2021-11-01")
        self.assertIn("external_ids", change["changed_fields"])
        self.assertNotIn("openalex", change["before"]["external_ids"])
        self.assertEqual(change["after"]["external_ids"]["openalex"], "W999")
        self.assertEqual(change["source"][0]["source"], "openalex")

    def test_unmatched_response_never_fills_same_title_record(self):
        self.run_refinement({"results": [raw_supplement(self.first(), doi="https://doi.org/10.5555/unrelated")], "complete": True})
        rows = load_data(self.output / "citing_papers.json")
        first = next(iter(rows.values()))[0]
        self.assertIsNone(first["abstract"])
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])

    def test_conflicting_doi_is_reported_and_queue_kept(self):
        self.first().external_ids["openalex"] = "W999"
        write_envelope(self.source / "citing_papers.json", self.groups, "source-run", STAMP)
        self.run_refinement({"results": [raw_supplement(self.first(), doi="https://doi.org/10.5555/wrong")], "complete": True})
        rows = load_data(self.output / "citing_papers.json")
        self.assertIsNone(next(iter(rows.values()))[0]["abstract"])
        self.assertTrue(any(issue["reason"] == "supplement_identity_conflict" for issue in load_data(self.output / "review_queue.json")))

    def test_batch_failure_keeps_original_queue_and_reports_failure(self):
        before = load_data(self.source / "citing_papers.json")
        self.run_refinement(error=SourceError("Mock rate limit", code="rate_limited", status_code=429))
        after = load_data(self.output / "citing_papers.json")
        self.assertEqual(queue_signature(before), queue_signature(after))
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])
        self.assertEqual(load_data(self.output / "retrieval_log.json")[0]["status"], "failed")
        self.assertTrue(any(issue["reason"] == "rate_limited" for issue in load_data(self.output / "review_queue.json")))

    def test_incomplete_batch_keeps_successful_updates_and_missing_queue_rows(self):
        self.run_refinement({"results": [raw_supplement(self.first())], "complete": False,
                             "missing": ["10.5555/citing-0-1"], "failures": [{"reason": "rate_limited"}]})
        rows = next(iter(load_data(self.output / "citing_papers.json").values()))
        self.assertEqual(rows[0]["abstract"], "Supplementary abstract")
        self.assertIsNone(rows[1]["abstract"])
        self.assertTrue(any(issue["reason"] == "batch_incomplete" for issue in load_data(self.output / "review_queue.json")))

    def test_all_input_envelopes_must_have_the_same_run_id(self):
        for name in ("scholar", "representative_papers", "citing_papers", "manifest", "coverage", "publication_records", "review_queue"):
            with self.subTest(name=name):
                path = self.source / f"{name}.json"
                original = path.read_text(encoding="utf-8")
                envelope = json.loads(original)
                envelope["run_id"] = "unrelated-run"
                path.write_text(json.dumps(envelope), encoding="utf-8")
                output = self.root / f"mismatch-{name}"
                with patch("scholar_a.sources.OpenAlexSource.batch_works", return_value={"results": [], "complete": True}):
                    with self.assertRaises(ValueError):
                        refine_run(self.source, output, settings(), self.client)
                path.write_text(original, encoding="utf-8")

    def test_experiment_input_is_rejected_before_network_or_output(self):
        path = self.source / "manifest.json"
        envelope = json.loads(path.read_text(encoding="utf-8"))
        envelope["data"]["run_role"] = "experiment"
        path.write_text(json.dumps(envelope), encoding="utf-8")
        with patch("scholar_a.sources.OpenAlexSource.batch_works") as batch:
            with self.assertRaises(ValueError):
                refine_run(self.source, self.output, settings(), self.client)
            batch.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_existing_destination_is_not_overwritten(self):
        self.output.mkdir()
        sentinel = self.output / "manifest.json"
        sentinel.write_text("KEEP EXISTING", encoding="utf-8")
        with patch("scholar_a.sources.OpenAlexSource.batch_works") as batch:
            with self.assertRaises(FileExistsError):
                refine_run(self.source, self.output, settings(), self.client)
            batch.assert_not_called()
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP EXISTING")

    def test_changed_cutoff_is_rejected(self):
        config = {**settings(), "cutoff_date": "2026-12-06"}
        with patch("scholar_a.sources.OpenAlexSource.batch_works") as batch:
            with self.assertRaises(ValueError):
                refine_run(self.source, self.output, config, self.client)
            batch.assert_not_called()

    def write_chronology(self, *, target=None, citing=None, target_date="2021-08", extra_pair=None):
        evidence = {"reviews": [{
            "target_paper_id": target or self.first().target_paper_id,
            "citing_id": citing or self.first().citing_id,
            "version_pairs": [{"version": "formal_publication",
                               "citing": {"date": "2021-11", "precision": "month", "source": "https://aclanthology.org/2021.emnlp-main.779/"},
                               "target": {"date": target_date, "precision": "month", "source": "https://aclanthology.org/2021.acl-long.198/"}}],
        }]}
        if extra_pair:
            evidence["reviews"][0]["version_pairs"].append(extra_pair)
        path = self.root / "chronology.json"
        path.write_text(json.dumps(evidence), encoding="utf-8")
        return path

    def test_curated_chronology_applies_only_to_exact_relation_without_semantic_label(self):
        groups = list(self.groups.values())
        groups[1][0].citing_id = groups[0][0].citing_id
        write_envelope(self.source / "citing_papers.json", self.groups, "source-run", STAMP)
        before = load_data(self.source / "citing_papers.json")
        self.run_refinement(chronology=self.write_chronology())
        after = load_data(self.output / "citing_papers.json")
        rows = list(after.values())
        self.assertEqual(rows[0][0]["chronological_order"], "later")
        self.assertEqual(rows[1][0]["chronological_order"], "same_year_order_unknown")
        self.assertEqual(queue_signature(before), queue_signature(after))
        self.assertEqual(rows[0][0]["publication_date"], "2021")
        self.assertEqual(rows[0][0]["publication_date_precision"], "year")
        self.assertNotIn("citation_intent", rows[0][0])
        review = load_data(self.output / "chronology_reviews.json")[0]
        self.assertTrue(review["applied"])
        self.assertEqual(review["comparisons"][0]["citing_interval"]["value"], "2021-11")
        self.assertEqual(review["comparisons"][0]["citing_interval"]["precision"], "month")
        self.assertIn("not citation-intent", review["limitation"])

    def test_overlapping_curated_dates_do_not_resolve_unknown_order(self):
        self.run_refinement(chronology=self.write_chronology(target_date="2021-11"))
        review = load_data(self.output / "chronology_reviews.json")[0]
        self.assertFalse(review["applied"])
        self.assertEqual(review["comparisons"][0]["status"], "overlap")
        self.assertEqual(review["new_order"], "same_year_order_unknown")

    def test_mixed_version_outcomes_do_not_override_original_conflict(self):
        pair = {"version": "arxiv_v1_submission",
                "citing": {"date": "2019-10-01", "precision": "day", "source": "https://arxiv.org/abs/1910.00001"},
                "target": {"date": "2019-11-01", "precision": "day", "source": "https://arxiv.org/abs/1911.00001"}}
        self.run_refinement(chronology=self.write_chronology(extra_pair=pair))
        review = load_data(self.output / "chronology_reviews.json")[0]
        self.assertFalse(review["applied"])
        self.assertEqual([item["status"] for item in review["comparisons"]], ["later", "earlier"])

    def test_curated_missing_relation_is_reported_without_modifying_other_relations(self):
        before = load_data(self.source / "citing_papers.json")
        self.run_refinement(chronology=self.write_chronology(citing="not-in-queue"))
        after = load_data(self.output / "citing_papers.json")
        self.assertEqual(queue_signature(before), queue_signature(after))
        self.assertEqual(load_data(self.output / "chronology_reviews.json"), [])
        self.assertTrue(any(issue["reason"] == "chronology_review_missing_relation" for issue in load_data(self.output / "review_queue.json")))


class PreprintFallbackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source, self.output = self.root / "source", self.root / "refined"
        self.groups = write_source(self.source)
        self.client = OfflineClient()
        self.paper = next(iter(self.groups.values()))[0]
        self.paper.external_ids.update({"openalex": "W1000", "arxiv": "2109.05093"})
        self.paper.publication_date = "2021-11"
        self.paper.publication_date_precision = "month"
        self.paper.venue = "Publisher proceedings"
        self.paper.cited_by_count = 9
        self.paper.full_text_candidates = ["https://example.org/publisher.pdf"]

    def save(self):
        write_envelope(self.source / "citing_papers.json", self.groups, "source-run", STAMP)

    def raw_preprint(self, *, arxiv="2109.05093"):
        return raw_supplement(
            self.paper, doi=f"https://doi.org/10.48550/arxiv.{arxiv}",
            publication_year=2020, publication_date="2020-09-01", publication_date_precision="day",
            cited_by_count=999, abstract_inverted_index={"Preprint": [0], "abstract": [1]},
            primary_location={"source": {"display_name": "Preprint repository"},
                              "is_oa": True, "pdf_url": "https://arxiv.org/pdf/2109.05093"},
        )

    def run_with_responses(self, responses):
        self.save()
        with patch("scholar_a.sources.OpenAlexSource.batch_works", side_effect=responses) as batch:
            manifest = refine_run(self.source, self.output, settings(), self.client)
        return manifest, batch

    def after(self):
        return next(iter(load_data(self.output / "citing_papers.json").values()))[0]

    def test_preprint_fallback_copies_only_abstract_with_version_provenance(self):
        before = self.paper.model_dump(mode="json")
        _, batch = self.run_with_responses([
            {"results": [], "complete": True},
            {"results": [self.raw_preprint()], "complete": True},
        ])
        after = self.after()
        self.assertEqual(batch.call_count, 2)
        self.assertEqual(batch.call_args_list[1].args, (["10.48550/arxiv.2109.05093"],))
        self.assertEqual(after["abstract"], "Preprint abstract")
        for field in ("paper_id", "citing_id", "target_paper_id", "title", "year", "publication_date",
                      "publication_date_precision", "venue", "cited_by_count", "external_ids", "full_text_candidates",
                      "candidate_selected", "selected_for_deep_read", "relation_status", "chronological_order"):
            with self.subTest(field=field):
                self.assertEqual(after[field], before[field])
        self.assertEqual(after["sources"][-1]["relation"], "preprint_abstract_supplement")
        change = load_data(self.output / "metadata_changes.json")[0]
        self.assertEqual(change["changed_fields"], ["abstract"])
        self.assertEqual(change["before"], {"abstract": None})
        self.assertEqual(change["after"], {"abstract": "Preprint abstract"})
        self.assertEqual(change["source_version"], "arxiv_preprint")
        self.assertIn("not verified", change["limitation"])
        self.assertEqual(change["source"][0]["relation"], "preprint_abstract_supplement")

    def test_wrong_arxiv_identifier_never_fills_abstract(self):
        _, batch = self.run_with_responses([
            {"results": [], "complete": True},
            {"results": [self.raw_preprint(arxiv="2109.09999")], "complete": True},
        ])
        self.assertEqual(batch.call_count, 2)
        self.assertIsNone(self.after()["abstract"])
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])

    def test_publisher_record_returned_for_arxiv_query_is_not_labelled_preprint(self):
        raw = self.raw_preprint()
        raw["doi"] = "https://doi.org/" + self.paper.external_ids["doi"]
        raw["ids"] = {"arxiv": "https://arxiv.org/abs/2109.05093"}
        self.run_with_responses([
            {"results": [], "complete": True}, {"results": [raw], "complete": True},
        ])
        self.assertIsNone(self.after()["abstract"])
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])
        self.assertFalse(any(p["relation"] == "preprint_abstract_supplement" for p in self.after()["sources"]))

    def test_failed_preprint_fallback_keeps_gap_and_failure_record(self):
        _, batch = self.run_with_responses([
            {"results": [], "complete": True},
            SourceError("Mock source unavailable", code="rate_limited", status_code=429),
        ])
        self.assertEqual(batch.call_count, 2)
        self.assertIsNone(self.after()["abstract"])
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])
        operations = load_data(self.output / "retrieval_log.json")
        self.assertEqual(operations[1]["operation"], "enrich_openalex_preprint_batch")
        self.assertEqual(operations[1]["status"], "failed")
        self.assertTrue(load_data(self.output / "quality.json")["queue_preserved"])

    def test_no_returned_abstract_stays_missing_without_claimed_improvement(self):
        raw = self.raw_preprint()
        raw["abstract_inverted_index"] = None
        self.run_with_responses([{"results": [], "complete": True}, {"results": [raw], "complete": True}])
        self.assertIsNone(self.after()["abstract"])
        quality = load_data(self.output / "quality.json")
        self.assertEqual(quality["before"]["selected"]["missing_abstract"], quality["after"]["selected"]["missing_abstract"])
        self.assertEqual(load_data(self.output / "metadata_changes.json"), [])

    def test_existing_abstract_does_not_trigger_preprint_fallback(self):
        self.paper.abstract = "Already available abstract"
        _, batch = self.run_with_responses([{"results": [], "complete": True}])
        self.assertEqual(batch.call_count, 1)
        self.assertEqual(self.after()["abstract"], "Already available abstract")

    def test_primary_batch_abstract_fill_avoids_fallback(self):
        raw = raw_supplement(self.paper, id="https://openalex.org/W1000")
        _, batch = self.run_with_responses([{"results": [raw], "complete": True}])
        self.assertEqual(batch.call_count, 1)
        self.assertEqual(self.after()["abstract"], "Supplementary abstract")

    def test_shared_preprint_is_requested_once_for_multiple_relations(self):
        other = list(self.groups.values())[1][0]
        other.external_ids["arxiv"] = self.paper.external_ids["arxiv"]
        _, batch = self.run_with_responses([
            {"results": [], "complete": True}, {"results": [self.raw_preprint()], "complete": True},
        ])
        self.assertEqual(batch.call_count, 2)
        self.assertEqual(batch.call_args_list[1].args[0], ["10.48550/arxiv.2109.05093"])
        changes = load_data(self.output / "metadata_changes.json")
        self.assertEqual({item["target_paper_id"] for item in changes}, {self.paper.target_paper_id, other.target_paper_id})

    def test_preprint_lookup_already_attempted_is_not_repeated(self):
        self.paper.external_ids = {"arxiv": "2109.05093"}
        _, batch = self.run_with_responses([{"results": [], "complete": True}])
        self.assertEqual(batch.call_count, 1)
        self.assertIn("10.48550/arxiv.2109.05093", batch.call_args.args[0])
        self.assertIsNone(self.after()["abstract"])

    def test_fallback_uses_same_client_and_does_not_reset_request_budget(self):
        self.save()
        client = self.client

        def bounded_response(adapter, identifiers):
            self.assertIs(adapter.client, client)
            if client.request_count >= 1:
                raise SourceError("Mock shared budget exhausted", code="request_budget_exhausted")
            client.request_count += 1
            return {"results": [], "complete": True}

        with patch("scholar_a.sources.OpenAlexSource.batch_works", autospec=True, side_effect=bounded_response) as batch:
            manifest = refine_run(self.source, self.output, {**settings(), "max_requests": 1}, client)
        self.assertEqual(batch.call_count, 2)
        self.assertEqual(client.request_count, 1)
        self.assertEqual(manifest["network_attempts"], 1)
        self.assertIsNone(self.after()["abstract"])
        self.assertTrue(any(issue["reason"] == "request_budget_exhausted" for issue in load_data(self.output / "review_queue.json")))


if __name__ == "__main__":
    unittest.main()
