from datetime import UTC, datetime

from scholar_a.models import Author, Paper
from scholar_a.normalize import openalex_paper, publication_order, s2_paper, within_cutoff
from scholar_a.ranking import deduplicate_papers, select_representatives

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def test_arxiv_doi_and_publisher_version_merge_with_explicit_arxiv_link():
    preprint = s2_paper({"paperId": "s1", "title": "ShadowGNN", "year": 2021,
                        "externalIds": {"DOI": "10.48550/arXiv.2104.04689", "ArXiv": "2104.04689v2"}}, NOW)
    publisher = Paper(paper_id="doi:10.18653/v1/2021.naacl-main.441", title="ShadowGNN",
                      external_ids={"doi": "10.18653/v1/2021.naacl-main.441", "arxiv": "2104.04689"})
    merged = deduplicate_papers([publisher, preprint])
    assert len(merged) == 1
    assert merged[0].external_ids["arxiv_doi"] == "10.48550/arxiv.2104.04689"
    assert merged[0].external_ids["doi"] == publisher.external_ids["doi"]


def test_year_precision_never_invents_publication_order():
    target = Paper(paper_id="t", title="T", year=2021, publication_date="2021-01-01", publication_date_precision="year")
    citing = Paper(paper_id="c", title="C", year=2021, publication_date="2021-02-01", publication_date_precision="day")
    assert publication_order(citing, target) == "same_year_order_unknown"
    assert publication_order(citing.model_copy(update={"year": 2020}), target) == "earlier"


def test_cutoff_respects_day_and_retains_explicit_unknowns():
    paper = Paper(paper_id="p", title="T", year=2026, publication_date="2026-12-06", publication_date_precision="day")
    assert not within_cutoff(paper, "2026-12-05")
    assert within_cutoff(paper.model_copy(update={"publication_date_precision": "year"}), "2026-12-05")


def test_openalex_uses_raw_authorship_name_not_mixed_profile_name():
    paper = openalex_paper({"id": "https://openalex.org/W1", "title": "T", "authorships": [
        {"raw_author_name": "Lu Chen", "author": {"display_name": "Chen Lü", "id": "https://openalex.org/A1"}}
    ]}, NOW)
    assert paper.authors[0].name == "Lu Chen"
    assert paper.venue is None
    assert "venue" in paper.missing_metadata
    assert "full_text_candidates" in paper.missing_metadata


def test_representative_scope_excludes_highly_cited_unrelated_work():
    papers = [Paper(paper_id="unrelated", title="Scientific evaluation", year=2020, cited_by_count=100000),
              Paper(paper_id="sql", title="Text-to-SQL parsing", year=2020, cited_by_count=2, authors=[Author(name="Lu Chen")])]
    assert [p.paper_id for p in select_representatives(papers, 3)] == ["sql"]
