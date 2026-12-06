"""Thin source adapters; platform records are deliberately not normalized.

API contracts checked 2026-12-06:
https://help.openalex.org/api/get-single-entities/
https://help.openalex.org/api/paging/
https://help.openalex.org/api/filtering/
https://api.semanticscholar.org/api-docs/
"""

from __future__ import annotations

from datetime import date
import json
import math
import re
from typing import Any
from urllib.parse import quote, unquote

from .http import JsonHttpClient, SourceError


def _openalex_key(identifier: str, prefix: str) -> str | None:
    cleaned = identifier.strip()
    cleaned = re.sub(r"^openalex:", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^https?://(?:api\.)?openalex\.org/(?:works/|authors/)?", "", cleaned, flags=re.IGNORECASE)
    return cleaned.upper() if re.fullmatch(rf"{prefix}\d+", cleaned, flags=re.IGNORECASE) else None


def _doi(identifier: str) -> str | None:
    cleaned = re.sub(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)", "", identifier.strip(), flags=re.IGNORECASE)
    return cleaned if re.match(r"^10\.\d{4,9}/\S+$", cleaned) else None


def _limit(value: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"limit must be an integer from 1 to {maximum}")
    return value


def _batch_identifier(identifier: str) -> tuple[str, str]:
    """Canonicalize identifier syntax only; never infer a paper's identity."""
    if not isinstance(identifier, str):
        raise SourceError("Expected a DOI or OpenAlex work ID", code="invalid_identifier")
    doi = _doi(identifier)
    if doi:
        if re.match(r"^https?://(?:dx\.)?doi\.org/", identifier.strip(), re.IGNORECASE):
            doi = unquote(doi)
        # OpenAlex documents quoted values, but not embedded-quote escaping.
        # Refuse an ambiguous filter rather than silently changing its meaning.
        if any(character in doi for character in ('"', "\\")) or any(character.isspace() for character in doi):
            raise SourceError("DOI cannot be represented as an exact filter value", code="invalid_identifier")
        return "doi", doi.lower()
    key = _openalex_key(identifier, "W")
    if key:
        return "openalex", key
    raise SourceError("Expected a DOI or OpenAlex work ID", code="invalid_identifier")


def _positive_pages(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("max_pages must be a positive integer")
    return value


class OpenAlexSource:
    BASE_URL = "https://api.openalex.org"
    PAGE_SIZE = 100  # 200 is legacy/deprecated; 100 is the supported maximum.

    def __init__(self, client: JsonHttpClient, api_key: str | None = None) -> None:
        self.client = client
        self._api_key = api_key

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        # Bearer auth is officially supported and keeps the key out of URLs.
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else None
        return self.client.get_json(f"{self.BASE_URL}/{path}", params=params, headers=headers)

    def work(self, identifier: str) -> dict[str, Any]:
        """Resolve a DOI directly, or fetch an explicit OpenAlex/external ID."""
        doi = _doi(identifier)
        lookup = f"https://doi.org/{doi}" if doi else _openalex_key(identifier, "W")
        if lookup is None and re.match(r"^(arxiv|pmid|pmcid|mag):\S+$", identifier.strip(), re.IGNORECASE):
            lookup = identifier.strip()
        if lookup is None and re.match(r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/\S+$", identifier.strip(), re.IGNORECASE):
            lookup = identifier.strip()
        if lookup is None:
            raise SourceError("Expected a DOI or explicit work identifier", code="invalid_identifier")
        return self._get(f"works/{quote(lookup, safe='/:')}")

    def batch_works(self, identifiers: list[str]) -> dict[str, Any]:
        """Fetch exact IDs in namespace-specific OR groups of at most 50.

        ``requested`` and ``missing`` contain unique canonical ``doi:...`` or
        ``openalex:W...`` identifiers in input order. Records and successful raw
        list responses are preserved, including unexpected/ambiguous matches.
        Only exact DOI/ID equality satisfies a request: titles, result order and
        merged-ID suggestions never silently choose an identity. A request
        failure stops later batches and retains all earlier results.
        """
        if not isinstance(identifiers, list):
            raise ValueError("identifiers must be a list")
        grouped: dict[str, list[str]] = {"doi": [], "openalex": []}
        requested: list[str] = []
        seen: set[str] = set()
        for identifier in identifiers:
            namespace, value = _batch_identifier(identifier)
            canonical = f"{namespace}:{value}"
            if canonical not in seen:
                seen.add(canonical)
                requested.append(canonical)
                grouped[namespace].append(value)

        results: list[dict[str, Any]] = []
        batches: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        found: set[str] = set()
        stop = False
        for namespace, values in grouped.items():
            for start in range(0, len(values), 50):
                chunk = values[start:start + 50]
                chunk_requested = [f"{namespace}:{value}" for value in chunk]
                if namespace == "doi":
                    # Quoting, not percent-encoding alone, protects commas and
                    # operator characters. httpx encodes the whole query once.
                    filter_values = [f'"https://doi.org/{value}"' for value in chunk]
                    filter_key = "doi"
                else:
                    filter_values, filter_key = chunk, "ids.openalex"
                params = {"filter": f"{filter_key}:{'|'.join(filter_values)}", "per_page": 100, "page": 1}
                try:
                    response = self._get("works", params)
                    batch = response.get("results")
                    if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
                        raise SourceError("OpenAlex list response lacks valid results", code="invalid_response")
                except SourceError as error:
                    failures.append({"requested": chunk_requested, "reason": error.code})
                    stop = True
                    break
                batches.append({"requested": chunk_requested, "response": response})
                results.extend(batch)
                for item in batch:
                    for field in ("doi", "id"):
                        candidate = item.get(field)
                        if not isinstance(candidate, str):
                            continue
                        try:
                            found_namespace, found_value = _batch_identifier(candidate)
                        except SourceError:
                            continue
                        # A DOI belongs in `doi`, and an OpenAlex ID in `id`.
                        if (field == "doi" and found_namespace == "doi") or (field == "id" and found_namespace == "openalex"):
                            found.add(f"{found_namespace}:{found_value}")
                metadata = response.get("meta")
                count = metadata.get("count") if isinstance(metadata, dict) else None
                if isinstance(count, int) and not isinstance(count, bool) and count > len(batch):
                    failures.append({"requested": chunk_requested, "reason": "batch_truncated"})
                if isinstance(metadata, dict) and metadata.get("timed_out") is True:
                    failures.append({"requested": chunk_requested, "reason": "source_timed_out"})
            if stop:
                break
        missing = [identifier for identifier in requested if identifier not in found]
        reason = failures[0]["reason"] if failures else ("missing_identifiers" if missing else "exhausted")
        return {
            "results": results, "requested": requested, "missing": missing,
            "complete": not missing and not failures, "reason": reason,
            "batches": batches, "failures": failures,
        }

    def author(self, identifier: str) -> dict[str, Any]:
        lookup = _openalex_key(identifier, "A")
        if lookup is None:
            orcid = re.sub(r"^(?:orcid:|https?://orcid\.org/)", "", identifier.strip(), flags=re.IGNORECASE)
            if re.fullmatch(r"\d{4}-\d{4}-\d{4}-[\dXx]{4}", orcid):
                lookup = f"https://orcid.org/{orcid}"
        if lookup is None:
            raise SourceError("Expected an OpenAlex author ID or ORCID", code="invalid_identifier")
        return self._get(f"authors/{quote(lookup, safe='/:')}")

    def _works(
        self, params: dict[str, Any], *, max_pages: int, limit: int | None = None,
        page_size: int | None = None,
    ) -> dict[str, Any]:
        """Return observed coverage, retaining pages when a later request fails."""
        results: list[dict[str, Any]] = []
        total: int | None = None
        pages = 0
        seen_pages: set[str] = set()
        seen_ids: set[str] = set()
        reason = "max_pages"
        complete = False
        # Basic paging works anonymously and is sufficient for this bounded run.
        per_page = self.PAGE_SIZE if page_size is None else page_size
        per_page = min(per_page, limit) if limit is not None else per_page
        page_cap = min(max_pages, 10_000 // per_page)
        for page in range(1, page_cap + 1):
            try:
                response = self._get("works", {**params, "per_page": per_page, "page": page})
                batch = response.get("results")
                if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
                    raise SourceError("OpenAlex list response lacks valid results", code="invalid_response")
                metadata = response.get("meta")
                reported_total = metadata.get("count") if isinstance(metadata, dict) else None
                if isinstance(reported_total, int) and not isinstance(reported_total, bool) and reported_total >= 0:
                    total = max(total or 0, reported_total)
            except SourceError as error:
                if pages == 0:
                    raise
                reason = error.code
                break
            pages += 1
            # Compare the page independent of order, even if an invalid source
            # omits IDs. Never count a repeated page toward reported coverage.
            signature = json.dumps(sorted(json.dumps(item, sort_keys=True) for item in batch))
            if batch and signature in seen_pages:
                reason = "repeated_page"
                break
            seen_pages.add(signature)
            overlap = False
            for item in batch:
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    if item_id in seen_ids:
                        overlap = True
                        continue
                    seen_ids.add(item_id)
                results.append(item)
            if overlap:
                reason = "overlapping_page"
                break
            if isinstance(metadata, dict) and metadata.get("timed_out") is True:
                reason = "source_timed_out"
                break
            if total is not None and len(results) >= total:
                complete, reason = True, "exhausted"
                break
            if len(batch) < per_page:
                complete = total is None or len(results) >= total
                reason = "exhausted" if complete else "inconsistent_total"
                break
            if limit is not None and len(results) >= limit:
                reason = "limit_reached"
                break
        else:
            if page_cap < max_pages:
                reason = "basic_paging_limit"
        if limit is not None and len(results) > limit:
            results = results[:limit]
            complete = False
            if reason == "exhausted":
                reason = "limit_reached"
        return {"results": results, "complete": complete, "reason": reason, "total": total, "pages": pages}

    def author_works(self, author_id: str, max_pages: int = 30) -> dict[str, Any]:
        _positive_pages(max_pages)
        key = _openalex_key(author_id, "A")
        if key is None:
            key = _openalex_key(str(self.author(author_id).get("id", "")), "A")
        if key is None:
            raise SourceError("OpenAlex author response has no author ID", code="invalid_response")
        return self._works(
            {"filter": f"authorships.author.id:{key}", "sort": "publication_date:desc"},
            max_pages=max_pages,
        )

    def citing_works(
        self, work_id: str, limit: int = 20, *, cutoff: str | None = None,
        page_size: int | None = None, max_pages: int | None = None,
    ) -> dict[str, Any]:
        _limit(limit, 10_000)
        if page_size is not None:
            _limit(page_size, self.PAGE_SIZE)
        per_page = min(page_size if page_size is not None else self.PAGE_SIZE, limit)
        if max_pages is not None:
            _positive_pages(max_pages)
        page_cap = math.ceil(limit / per_page)
        if max_pages is not None:
            page_cap = min(page_cap, max_pages)
        if cutoff is not None:
            if not isinstance(cutoff, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cutoff):
                raise ValueError("cutoff must be a date in YYYY-MM-DD format")
            try:
                date.fromisoformat(cutoff)
            except ValueError:
                raise ValueError("cutoff must be a valid calendar date") from None
        key = _openalex_key(work_id, "W")
        if key is None:
            key = _openalex_key(str(self.work(work_id).get("id", "")), "W")
        if key is None:
            raise SourceError("OpenAlex work response has no work ID", code="invalid_response")
        # A result's references contain the target: these are incoming citations.
        filters = f"cites:{key}" + (f",to_publication_date:{cutoff}" if cutoff is not None else "")
        return self._works(
            {"filter": filters, "sort": "cited_by_count:desc"},
            max_pages=page_cap, limit=limit, page_size=page_size,
        )

    def search_works(self, query: str, limit: int = 10) -> dict[str, Any]:
        _limit(limit, 10_000)
        if not query.strip():
            raise ValueError("query must not be empty")
        return self._works({"search": query.strip()}, max_pages=math.ceil(limit / self.PAGE_SIZE), limit=limit)


class SemanticScholarSource:
    BASE_URL = "https://api.semanticscholar.org/graph/v1"
    PAPER_FIELDS = "paperId,externalIds,title,year,venue,url,authors,citationCount,referenceCount,isOpenAccess,openAccessPdf"
    AUTHOR_FIELDS = "authorId,externalIds,url,name,affiliations,homepage,paperCount,citationCount,hIndex"

    def __init__(self, client: JsonHttpClient, api_key: str | None = None) -> None:
        self.client = client
        self._api_key = api_key

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = {"x-api-key": self._api_key} if self._api_key else None
        return self.client.get_json(f"{self.BASE_URL}/{path}", params=params, headers=headers)

    @staticmethod
    def _identifier(identifier: str) -> str:
        cleaned = identifier.strip()
        if not cleaned:
            raise SourceError("Expected a paper identifier", code="invalid_identifier")
        doi = _doi(cleaned)
        if doi:
            cleaned = f"DOI:{doi}"
        cleaned = re.sub(r"^(?:semanticscholar|s2):", "", cleaned, flags=re.IGNORECASE)
        if re.match(r"^https?://", cleaned, re.IGNORECASE):
            cleaned = f"URL:{cleaned}"
        return quote(cleaned, safe=":")

    def paper(self, identifier: str, *, include_references: bool = True) -> dict[str, Any]:
        fields = self.PAPER_FIELDS + (",references" if include_references else "")
        return self._get(f"paper/{self._identifier(identifier)}", {"fields": fields})

    def citations(self, paper_id: str, limit: int = 20, *, offset: int = 0) -> dict[str, Any]:
        _limit(limit, 1000)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        # The raw data entries contain citingPaper, not the opposite citedPaper.
        return self._get(f"paper/{self._identifier(paper_id)}/citations", {
            "fields": f"{self.PAPER_FIELDS},contexts,intents,isInfluential",
            "limit": limit, "offset": offset,
        })

    def search(self, query: str, limit: int = 10) -> dict[str, Any]:
        _limit(limit, 100)
        if not query.strip():
            raise ValueError("query must not be empty")
        return self._get("paper/search", {"query": query.strip(), "limit": limit, "fields": self.PAPER_FIELDS})

    @staticmethod
    def _author_id(identifier: str) -> str:
        cleaned = re.sub(r"^(?:semanticscholar|s2):", "", identifier.strip(), flags=re.IGNORECASE)
        url_match = re.fullmatch(r"https?://(?:www\.)?semanticscholar\.org/author/(?:[^/]+/)?(\d+)/?", cleaned)
        if url_match:
            cleaned = url_match.group(1)
        if not re.fullmatch(r"\d+", cleaned):
            raise SourceError("Expected a Semantic Scholar author ID", code="invalid_identifier")
        return cleaned

    def author(self, identifier: str) -> dict[str, Any]:
        return self._get(f"author/{self._author_id(identifier)}", {"fields": self.AUTHOR_FIELDS})

    def author_papers(self, author_id: str, max_pages: int = 30) -> dict[str, Any]:
        """Fetch raw papers, following API offsets rather than assuming a stride.

        The author profile supplies the reported paperCount because this list
        endpoint does not necessarily supply a total. Calling author() separately
        first reuses that same cached request.
        """
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer")
        key = self._author_id(author_id)
        profile = self.author(key)
        reported_count = profile.get("paperCount")
        total = reported_count if isinstance(reported_count, int) and not isinstance(reported_count, bool) and reported_count >= 0 else None
        results: list[dict[str, Any]] = []
        pages = 0
        offset = 0
        seen_offsets: set[int] = set()
        seen_pages: set[tuple[str, ...]] = set()
        complete, reason = False, "max_pages"
        for _ in range(max_pages):
            try:
                response = self._get(f"author/{key}/papers", {
                    "fields": self.PAPER_FIELDS, "limit": 100, "offset": offset,
                })
                batch = response.get("data")
                if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
                    raise SourceError("Semantic Scholar list response lacks valid data", code="invalid_response")
            except SourceError as error:
                if pages == 0:
                    raise
                reason = error.code
                break
            pages += 1
            seen_offsets.add(offset)
            signature = tuple(str(item.get("paperId", "")) for item in batch)
            if batch and all(signature) and signature in seen_pages:
                reason = "repeated_page"
                break
            seen_pages.add(signature)
            results.extend(batch)
            next_offset = response.get("next")
            if next_offset is None:
                complete = total is None or len(results) >= total
                reason = "exhausted" if complete else "inconsistent_total"
                break
            if (
                isinstance(next_offset, bool) or not isinstance(next_offset, int)
                or next_offset <= offset or next_offset in seen_offsets or not batch
            ):
                reason = "invalid_next_offset"
                break
            offset = next_offset
        return {"results": results, "complete": complete, "reason": reason, "total": total, "pages": pages}
