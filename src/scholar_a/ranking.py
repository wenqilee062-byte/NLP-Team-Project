"""Conservative deduplication and auditable, deterministic sampling heuristics.

These functions select material to inspect. They never infer positive impact,
author fame, or absence of impact from metadata or failed retrieval.
"""

from __future__ import annotations

import re
import unicodedata
from typing import TypeVar

from .models import Author, CitingPaper, Paper

PaperT = TypeVar("PaperT", bound=Paper)


def _normalise(text: str) -> str:
    return " ".join(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()).split())


def _doi(value: str) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I).casefold().rstrip("/")


def _arxiv(value: str) -> str:
    text = re.sub(r"^(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", "", value.strip(), flags=re.I)
    text = re.sub(r"\.pdf$", "", text, flags=re.I)
    return re.sub(r"v\d+$", "", text, flags=re.I).casefold().rstrip("/")


def _ids(paper: Paper, namespace: str) -> set[str]:
    normaliser = _doi if namespace == "doi" else _arxiv
    return {
        normaliser(value)
        for key, value in paper.external_ids.items()
        if (key.casefold() == namespace or key.casefold().startswith(namespace + "_alias_")) and value.strip()
    }


def _author_names(paper: Paper) -> set[str]:
    return {_normalise(author.name) for author in paper.authors if _normalise(author.name)}


def _same_paper(left: Paper, right: Paper) -> bool:
    # A citation relation is a separate record for each target paper.
    if isinstance(left, CitingPaper) != isinstance(right, CitingPaper):
        return False
    if isinstance(left, CitingPaper) and left.target_paper_id != right.target_paper_id:
        return False
    left_doi, right_doi = _ids(left, "doi"), _ids(right, "doi")
    if left_doi and right_doi and left_doi != right_doi:
        return False
    if left_doi & right_doi or _ids(left, "arxiv") & _ids(right, "arxiv"):
        return True
    if left.paper_id == right.paper_id:
        return True
    return bool(
        _normalise(left.title) == _normalise(right.title)
        and _author_names(left) & _author_names(right)
        and left.year is not None
        and right.year is not None
        and abs(left.year - right.year) <= 1
    )


def _union(left: list[str], right: list[str]) -> list[str]:
    return list(dict.fromkeys([*left, *right]))


def _merge_ids(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    """Keep the first ID and retain differing IDs as namespace_alias_N."""
    merged = dict(left)
    for key, value in right.items():
        if key not in merged:
            merged[key] = value
            continue
        if merged[key] == value:
            continue
        if key.casefold() == "doi" and _doi(merged[key]) == _doi(value):
            continue
        if key.casefold() == "arxiv" and _arxiv(merged[key]) == _arxiv(value):
            # Keep the concrete version string too: it identifies the source read.
            pass
        base = re.sub(r"_alias_\d+$", "", key)
        if any(v == value for k, v in merged.items() if k == base or k.startswith(base + "_alias_")):
            continue
        number = 1
        while f"{base}_alias_{number}" in merged:
            number += 1
        merged[f"{base}_alias_{number}"] = value
    return merged


def _merge_authors(left: list[Author], right: list[Author]) -> list[Author]:
    authors = [author.model_copy(deep=True) for author in left]
    for incoming in right:
        existing = next((author for author in authors if _normalise(author.name) == _normalise(incoming.name)), None)
        if existing is None:
            authors.append(incoming.model_copy(deep=True))
        else:
            existing.external_ids = _merge_ids(existing.external_ids, incoming.external_ids)
            existing.institutions = _union(existing.institutions, incoming.institutions)
    return authors


def _merge(left: PaperT, right: PaperT) -> PaperT:
    merged = left.model_copy(deep=True)
    merged.external_ids = _merge_ids(left.external_ids, right.external_ids)
    if left.paper_id != right.paper_id:
        merged.external_ids = _merge_ids(merged.external_ids, {"paper_id_alias_1": right.paper_id})
    merged.authors = _merge_authors(left.authors, right.authors)
    merged.full_text_candidates = _union(left.full_text_candidates, right.full_text_candidates)
    known_counts = [value for value in (left.cited_by_count, right.cited_by_count) if value is not None]
    merged.cited_by_count = max(known_counts) if known_counts else None
    seen_sources = {source.model_dump_json() for source in merged.sources}
    for source in right.sources:
        if source.model_dump_json() not in seen_sources:
            merged.sources.append(source.model_copy(deep=True))
            seen_sources.add(source.model_dump_json())
    for field in ("year", "venue", "abstract", "contribution", "selection_reason"):
        if getattr(merged, field) is None and getattr(right, field) is not None:
            setattr(merged, field, getattr(right, field))
    # Keep date and precision together; do not invent day precision for a year.
    if merged.publication_date is None and right.publication_date is not None:
        merged.publication_date = right.publication_date
        merged.publication_date_precision = right.publication_date_precision
    if isinstance(merged, CitingPaper) and isinstance(right, CitingPaper):
        merged.discovery_methods = _union(merged.discovery_methods, right.discovery_methods)
        if right.relation_status == "database_confirmed":
            merged.relation_status = "database_confirmed"
        if merged.citing_id != right.citing_id:
            merged.external_ids = _merge_ids(merged.external_ids, {"citing_id_alias_1": right.citing_id})
        merged.candidate_selected = left.candidate_selected or right.candidate_selected
        merged.selected_for_deep_read = left.selected_for_deep_read or right.selected_for_deep_read
    return merged


def deduplicate_papers(papers: list[PaperT]) -> list[PaperT]:
    """Return copies, merging known IDs or exact title+author+year matches.

    Conflicting DOIs never merge. The fallback needs author overlap and two
    known years within one year. No fuzzy-title or initials-only matching is
    used. First-seen metadata wins, missing fields are filled, counts use max,
    and alternate IDs, full-text links and source records are retained.
    """
    result: list[PaperT] = []
    for paper in papers:
        match = next((i for i, old in enumerate(result) if _same_paper(old, paper)), None)
        if match is None:
            result.append(paper.model_copy(deep=True))
        else:
            result[match] = _merge(result[match], paper)
            # A later record may explicitly connect a DOI-only and arXiv-only
            # record. Consolidate that bridge, but never broaden title matching
            # transitively through the union of several author lists.
            while True:
                bridge = next((
                    i for i, old in enumerate(result)
                    if i != match and _same_paper(result[match], old)
                    and (
                        result[match].paper_id == old.paper_id
                        or bool(_ids(result[match], "doi") & _ids(old, "doi"))
                        or bool(_ids(result[match], "arxiv") & _ids(old, "arxiv"))
                    )
                ), None)
                if bridge is None:
                    break
                result[match] = _merge(result[match], result[bridge])
                result.pop(bridge)
                if bridge < match:
                    match -= 1
    return result


def _direction(paper: Paper) -> str:
    text = _normalise(paper.title + " " + (paper.abstract or ""))
    if re.search(r"\bsql\b|\bsemantic parsing\b", text):
        return "text-to-sql/semantic-parsing"
    if re.search(r"\bdialog(?:ue)?\b|\bconversational\b|\bstate tracking\b", text):
        return "dialogue"
    return "other/unknown"


def _stable_key(paper: Paper) -> tuple[str, str]:
    return (_normalise(paper.title), paper.paper_id)


def select_representatives(papers: list[Paper], limit: int = 3, cutoff_year: int = 2026) -> list[Paper]:
    """Select at most limit real papers with reasons, without impact labels.

    Only SQL/dialogue candidates are eligible. Greedy priorities: age >=2 years, an uncovered direction,
    available full-text links, citation count, recency, title and stable ID.
    Future-dated papers are excluded. Missing metadata remains unknown.
    Keywords are a disclosed sampling heuristic, not contribution annotations.
    """
    if limit < 0:
        raise ValueError("limit must be non-negative")
    remaining = [paper for paper in deduplicate_papers(papers) if (paper.year is None or paper.year <= cutoff_year) and _direction(paper) != "other/unknown"]
    selected: list[Paper] = []
    directions: set[str] = set()
    while remaining and len(selected) < limit:
        def key(paper: Paper) -> tuple:
            direction = _direction(paper)
            return (
                -(paper.year is not None and paper.year <= cutoff_year - 2),
                -(direction != "other/unknown" and direction not in directions),
                -bool(paper.full_text_candidates),
                -(paper.cited_by_count if paper.cited_by_count is not None else -1),
                -(paper.year if paper.year is not None else -1),
                *_stable_key(paper),
            )
        paper = min(remaining, key=key)
        remaining.remove(paper)
        direction = _direction(paper)
        age = "unknown" if paper.year is None else ("at least 2 years" if paper.year <= cutoff_year - 2 else "under 2 years")
        new_direction = direction != "other/unknown" and direction not in directions
        paper.selection_reason = (
            f"Representative heuristic: age={age}; keyword direction={direction}; "
            f"new direction={new_direction}; full-text link={bool(paper.full_text_candidates)}; "
            f"citation count={paper.cited_by_count if paper.cited_by_count is not None else 'unknown'}. "
            "Priorities: maturity, direction coverage, full text, citation count, recency, stable ID; "
            "not a positive-impact judgment."
        )
        directions.add(direction)
        selected.append(paper)
    return selected


def _team_proxy(paper: Paper) -> tuple[str, ...]:
    institutions = sorted({_normalise(value) for author in paper.authors for value in author.institutions if value.strip()})
    if institutions:
        return tuple("institution:" + value for value in institutions)
    # An author-set proxy is reproducible, not proof of independent teams.
    return tuple("author:" + value for value in sorted(_author_names(paper)))


def select_candidates(papers: list[CitingPaper], limit: int = 20, deep_read_limit: int = 10) -> list[CitingPaper]:
    """Return all unique records, flagging candidate and deep-read selections.

    Candidate priorities are confirmed relation, new known year, new known
    institution/author-set proxy, full-text links, recency and stable IDs.
    Deep-read slots go only to confirmed selected candidates, preferring those
    with full-text links. No author fame or positive label enters selection.
    Excluded/unverified records remain available for coverage accounting.
    """
    if limit < 0 or deep_read_limit < 0:
        raise ValueError("limits must be non-negative")
    remaining = deduplicate_papers(papers)
    for paper in remaining:
        paper.candidate_selected = False
        paper.selected_for_deep_read = False
    selected: list[CitingPaper] = []
    years: set[int] = set()
    teams: set[tuple[str, ...]] = set()
    while remaining and len(selected) < limit:
        def key(paper: CitingPaper) -> tuple:
            team = _team_proxy(paper)
            return (
                -(paper.relation_status == "database_confirmed"),
                -(paper.year is not None and paper.year not in years),
                -(bool(team) and team not in teams),
                -bool(paper.full_text_candidates),
                -(paper.year if paper.year is not None else -1),
                *_stable_key(paper),
                paper.target_paper_id,
                paper.citing_id,
            )
        paper = min(remaining, key=key)
        remaining.remove(paper)
        team = _team_proxy(paper)
        paper.candidate_selected = True
        paper.selection_reason = (
            f"Candidate selected: relation={paper.relation_status}; "
            f"new known year={paper.year is not None and paper.year not in years}; "
            f"new known institution/author-set proxy={bool(team) and team not in teams}; "
            f"full-text link={bool(paper.full_text_candidates)}. "
            "Proxy diversity does not establish independent research teams."
        )
        if paper.year is not None:
            years.add(paper.year)
        if team:
            teams.add(team)
        selected.append(paper)
    confirmed = [paper for paper in selected if paper.relation_status == "database_confirmed"]
    # Stable sorting retains candidate diversity order within each availability group.
    confirmed.sort(key=lambda paper: not bool(paper.full_text_candidates))
    for paper in confirmed[:deep_read_limit]:
        paper.selected_for_deep_read = True
    for paper in selected:
        if paper.selected_for_deep_read:
            note = "Deep read selected; full-text availability still requires retrieval."
        elif paper.relation_status != "database_confirmed":
            note = "Deep read not selected: citation relation requires verification."
        else:
            note = "Deep read not selected: budget limit."
        paper.selection_reason += " " + note
    remaining.sort(key=lambda paper: (*_stable_key(paper), paper.target_paper_id, paper.citing_id))
    for paper in remaining:
        paper.selection_reason = "Candidate not selected: candidate budget limit; retained for coverage accounting."
    return selected + remaining
