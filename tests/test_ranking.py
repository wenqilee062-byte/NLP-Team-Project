"""Adversarial identity and sampling cases; no live APIs or model calls."""

import unittest
from datetime import datetime, timezone

from scholar_a.models import Author, CitingPaper, Paper, Provenance
from scholar_a.ranking import deduplicate_papers, select_candidates, select_representatives


def paper(identifier: str, title: str = "A paper", **kwargs) -> Paper:
    return Paper(paper_id=identifier, title=title, **kwargs)


def citing(identifier: str, **kwargs) -> CitingPaper:
    values = {"paper_id": identifier, "title": f"Paper {identifier}", "citing_id": identifier,
              "target_paper_id": "target", "relation_status": "database_confirmed"}
    values.update(kwargs)
    return CitingPaper(**values)


class DeduplicationTests(unittest.TestCase):
    def test_same_title_different_authors_or_unknown_year_do_not_merge(self):
        records = [paper("a", year=2021, authors=[Author(name="Lu Chen")]),
                   paper("b", year=2021, authors=[Author(name="Rui Wang")]),
                   paper("c", authors=[Author(name="Lu Chen")])]
        self.assertEqual(len(deduplicate_papers(records)), 3)

    def test_conflicting_dois_override_other_similarity(self):
        records = [paper("a", year=2021, authors=[Author(name="Lu Chen")], external_ids={"doi": "10.1234/one", "arxiv": "2101.00001"}),
                   paper("b", year=2021, authors=[Author(name="Lu Chen")], external_ids={"doi": "10.1234/two", "arxiv": "2101.00001v2"})]
        self.assertEqual(len(deduplicate_papers(records)), 2)

    def test_exact_title_author_and_nearby_year_fallback(self):
        records = [paper("a", "A Text-to-SQL Model", year=2021, authors=[Author(name="Lu Chen")]),
                   paper("b", "A text to SQL model!", year=2022, authors=[Author(name="Lu Chen")]),
                   paper("c", "A text to SQL models", year=2022, authors=[Author(name="Lu Chen")])]
        self.assertEqual(len(deduplicate_papers(records)), 2)

    def test_versions_keep_sources_ids_links_and_max_count(self):
        when = datetime(2026, 12, 5, tzinfo=timezone.utc)
        records = [paper("a", "Preprint title", external_ids={"arxiv": "2101.00001v1", "openalex": "W1"}, cited_by_count=12,
                         full_text_candidates=["https://arxiv.org/pdf/2101.00001v1"],
                         sources=[Provenance(source="OpenAlex", url="https://openalex.org/W1", retrieved_at=when)]),
                   paper("b", "Final title", external_ids={"arxiv": "https://arxiv.org/abs/2101.00001v2", "openalex": "W2"}, cited_by_count=9,
                         full_text_candidates=["https://example.org/final.pdf"],
                         sources=[Provenance(source="S2", url="https://example.org/s2", retrieved_at=when)])]
        merged = deduplicate_papers(records)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].cited_by_count, 12)
        self.assertEqual(len(merged[0].sources), 2)
        self.assertEqual(len(merged[0].full_text_candidates), 2)
        self.assertIn("W2", merged[0].external_ids.values())
        self.assertIn("b", merged[0].external_ids.values())
        self.assertIn("https://arxiv.org/abs/2101.00001v2", merged[0].external_ids.values())
        self.assertEqual(records[0].external_ids, {"arxiv": "2101.00001v1", "openalex": "W1"})

    def test_later_explicit_id_bridge_merges_versions(self):
        records = [paper("a", "Published", external_ids={"doi": "https://doi.org/10.1234/ABC"}),
                   paper("b", "Draft", external_ids={"arxiv": "2101.00001v1"}),
                   paper("c", "Linked version", external_ids={"doi": "10.1234/abc", "arxiv": "2101.00001v2"})]
        self.assertEqual(len(deduplicate_papers(records)), 1)

    def test_citation_relations_for_different_targets_remain_separate(self):
        records = [citing("one", target_paper_id="target-a"), citing("one", target_paper_id="target-b")]
        self.assertEqual(len(deduplicate_papers(records)), 2)


class SelectionTests(unittest.TestCase):
    def test_representative_diversity_maturity_and_no_fabrication(self):
        records = [paper("sql-high", "Text-to-SQL parser", year=2021, cited_by_count=100, full_text_candidates=["https://example.org/a"]),
                   paper("sql-next", "SQL modeling", year=2020, cited_by_count=90, full_text_candidates=["https://example.org/b"]),
                   paper("dialog", "Dialogue state tracking", year=2022, cited_by_count=8),
                   paper("young", "Dialogue modeling", year=2026, cited_by_count=1000),
                   paper("future", "Dialogue planning", year=2027, cited_by_count=2000)]
        chosen = select_representatives(records, limit=3, cutoff_year=2026)
        self.assertEqual([p.paper_id for p in chosen], ["sql-high", "dialog", "sql-next"])
        self.assertTrue(all(p.selection_reason and "not a positive-impact judgment" in p.selection_reason for p in chosen))
        self.assertTrue(all(p.contribution is None for p in chosen))
        self.assertTrue(all(p.selection_reason is None for p in records))
        self.assertEqual(select_representatives([], limit=3), [])
        self.assertEqual(len(select_representatives(records[:1], limit=3)), 1)

    def test_deterministic_candidate_selection_keeps_excluded_records(self):
        records = [citing("a", year=2024, authors=[Author(name="Team A")], full_text_candidates=["https://example.org/a"]),
                   citing("b", year=2024, authors=[Author(name="Team A")]),
                   citing("c", year=2022, authors=[Author(name="Team B")]),
                   citing("d", year=2026, relation_status="needs_verification", full_text_candidates=["https://example.org/d"])]
        chosen = select_candidates(records, limit=2, deep_read_limit=1)
        reverse = select_candidates(list(reversed(records)), limit=2, deep_read_limit=1)
        self.assertEqual(chosen, reverse)
        self.assertEqual(len(chosen), 4)
        self.assertEqual([p.paper_id for p in chosen if p.candidate_selected], ["a", "c"])
        self.assertEqual([p.paper_id for p in chosen if p.selected_for_deep_read], ["a"])
        self.assertTrue(all(not p.candidate_selected for p in records))
        self.assertTrue(all(p.selection_reason for p in chosen))

    def test_unverified_search_hits_never_become_confirmed_deep_reads(self):
        record = citing("search", relation_status="needs_verification", selected_for_deep_read=True,
                        full_text_candidates=["https://example.org/paper"])
        selected = select_candidates([record], limit=20, deep_read_limit=10)[0]
        self.assertTrue(selected.candidate_selected)
        self.assertFalse(selected.selected_for_deep_read)
        self.assertEqual(selected.relation_status, "needs_verification")
        self.assertIn("requires verification", selected.selection_reason)

    def test_unknowns_are_not_invented_and_zero_budget_retains_candidates(self):
        record = citing("unknown")
        selected = select_candidates([record], limit=0, deep_read_limit=0)
        self.assertEqual(len(selected), 1)
        self.assertFalse(selected[0].candidate_selected)
        self.assertFalse(selected[0].selected_for_deep_read)
        self.assertIsNone(selected[0].year)
        self.assertIsNone(selected[0].cited_by_count)
        self.assertEqual(selected[0].authors, [])
        self.assertEqual(select_representatives([], limit=0), [])
        with self.assertRaises(ValueError):
            select_candidates([record], limit=-1)
        with self.assertRaises(ValueError):
            select_representatives([], limit=-1)


if __name__ == "__main__":
    unittest.main()
