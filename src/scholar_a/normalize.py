"""Normalize source metadata without inferring citation intent or author fame."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from .models import Author, Paper, Provenance


def doi_key(value: str) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", value, flags=re.I).strip().lower()


def paper_id(ids: dict[str, str]) -> str:
    for namespace in ("doi", "arxiv", "openalex", "semantic_scholar"):
        if ids.get(namespace):
            return f"{namespace}:{ids[namespace]}"
    raise ValueError("A source record needs an explicit paper identifier")


def normalize_version_ids(ids: dict[str, str]) -> dict[str, str]:
    """An arXiv DOI names a preprint, not a conflicting publisher DOI."""
    if ids.get("doi", "").startswith("10.48550/arxiv."):
        preprint_doi = ids.pop("doi")
        ids["arxiv_doi"] = preprint_doi
        ids.setdefault("arxiv", preprint_doi.split("arxiv.", 1)[1])
    if ids.get("arxiv"):
        ids["arxiv"] = re.sub(r"v\d+$", "", ids["arxiv"], flags=re.I)
    return ids


def _url(value: object) -> str | None:
    if isinstance(value, str) and urlparse(value).scheme in {"https", "http"}:
        return value
    return None


def openalex_paper(raw: dict, retrieved_at: datetime, query: str | None = None, relation: str | None = None) -> Paper:
    if not raw.get("id") or not (raw.get("title") or raw.get("display_name")):
        raise ValueError("OpenAlex paper is missing its identity/title")
    ids = {"openalex": raw["id"].rsplit("/", 1)[-1]}
    if raw.get("doi"):
        ids["doi"] = doi_key(raw["doi"])
    arxiv = (raw.get("ids") or {}).get("arxiv")
    if arxiv:
        ids["arxiv"] = re.sub(r"v\d+$", "", arxiv.rsplit("/", 1)[-1])
    normalize_version_ids(ids)
    authors = []
    for item in raw.get("authorships", []):
        author = item.get("author") or {}
        name = item.get("raw_author_name") or author.get("display_name")
        if name:
            authors.append(Author(name=name, external_ids={"openalex": author["id"].rsplit("/", 1)[-1]} if author.get("id") else {},
                                  institutions=[i["display_name"] for i in item.get("institutions", []) if i.get("display_name")]))
    locations = [raw.get("primary_location") or {}, raw.get("best_oa_location") or {}, *raw.get("locations", [])]
    urls = list(dict.fromkeys(u for loc in locations for value in [loc.get("pdf_url"), loc.get("landing_page_url") if loc.get("is_oa") else None] if (u := _url(value))))
    inverted = raw.get("abstract_inverted_index") or {}
    words = {position: word for word, positions in inverted.items() for position in positions}
    abstract = " ".join(words[i] for i in sorted(words)) if words else None
    primary = raw.get("primary_location") or {}
    venue = (primary.get("source") or {}).get("display_name") or primary.get("raw_source_name")
    paper = Paper(paper_id=paper_id(ids), title=raw.get("title") or raw["display_name"], year=raw.get("publication_year"),
                 publication_date=raw.get("publication_date"), publication_date_precision=raw.get("publication_date_precision"),
                 authors=authors, venue=venue, external_ids=ids, cited_by_count=raw.get("cited_by_count"), abstract=abstract,
                 full_text_candidates=urls, sources=[Provenance(source="openalex", url=f"https://api.openalex.org/works/{ids['openalex']}", retrieved_at=retrieved_at, query=query, relation=relation)])
    return note_missing(paper)


def s2_paper(raw: dict, retrieved_at: datetime, query: str | None = None, relation: str | None = None) -> Paper:
    if not raw.get("paperId") or not raw.get("title"):
        raise ValueError("Semantic Scholar paper is missing its identity/title")
    ids = {"semantic_scholar": raw["paperId"]}
    for key, value in (raw.get("externalIds") or {}).items():
        if value is not None:
            namespace = {"DOI": "doi", "ArXiv": "arxiv", "ACL": "acl"}.get(key, key.lower())
            ids[namespace] = doi_key(str(value)) if namespace == "doi" else str(value)
    normalize_version_ids(ids)
    authors = [Author(name=a["name"], external_ids={"semantic_scholar": str(a["authorId"])} if a.get("authorId") else {}) for a in raw.get("authors", []) if a.get("name")]
    fulltext = _url((raw.get("openAccessPdf") or {}).get("url"))
    paper = Paper(paper_id=paper_id(ids), title=raw["title"], year=raw.get("year"), authors=authors, venue=raw.get("venue") or None,
                 external_ids=ids, cited_by_count=raw.get("citationCount"), abstract=raw.get("abstract"),
                 full_text_candidates=[fulltext] if fulltext else [],
                 sources=[Provenance(source="semantic_scholar", url=f"https://api.semanticscholar.org/graph/v1/paper/{raw['paperId']}", retrieved_at=retrieved_at, query=query, relation=relation)])
    return note_missing(paper)


def note_missing(paper: Paper) -> Paper:
    paper.missing_metadata = {field: "Not supplied by this source/query; unknown, not absent in reality."
                              for field in ("year", "venue", "abstract", "publication_date", "publication_date_precision", "cited_by_count")
                              if getattr(paper, field) is None}
    if not paper.full_text_candidates:
        paper.missing_metadata["full_text_candidates"] = "No public full-text link supplied; B may search for other versions."
    if not paper.authors:
        paper.missing_metadata["authors"] = "No authors supplied by source."
    return paper


def within_cutoff(paper: Paper, cutoff: str) -> bool:
    """Exclude known future records; unknown/month/year precision stays explicit."""
    if paper.year is not None and paper.year > int(cutoff[:4]):
        return False
    if paper.publication_date and paper.publication_date_precision == "day":
        return paper.publication_date <= cutoff
    return True


def publication_order(citing: Paper, target: Paper) -> str:
    """Metadata screening only; unknown dates are not invented."""
    if citing.year is None or target.year is None:
        return "unknown"
    if citing.year != target.year:
        return "later" if citing.year > target.year else "earlier"
    if all(p.publication_date and p.publication_date_precision == "day" for p in (citing, target)):
        return "earlier" if citing.publication_date < target.publication_date else "same_or_later"
    return "same_year_order_unknown"
