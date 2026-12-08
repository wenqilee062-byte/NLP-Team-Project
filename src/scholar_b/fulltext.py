"""Full-text retrieval and parsing for citing papers.

Retrieval is bounded (request count and elapsed time), cached and retried; an
offline mode serves only previously cached responses and reports explicit miss
failures. Parsing uses PyMuPDF as the first-choice extractor and records the
document pages with their raw full text for citation location. GROBID is an
optional, not-deployed escalation kept behind an explicit configuration flag.

Reduced scope: the extractor and locator are deterministic heuristics. They
produce candidate citation passages that the orchestrator then classifies; they
never assert a citation-intent conclusion on their own.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx


def _pymupdf():
    """Lazily import the optional PDF parser so the rest of B stays importable."""
    try:
        import pymupdf
    except ImportError as error:
        raise FullTextError("PyMuPDF is not installed; run `pip install pymupdf` (member B parser)", code="pymupdf_missing") from error
    return pymupdf


class FullTextError(RuntimeError):
    """A retrieval/parse step failed without leaking response bodies or secrets."""

    def __init__(self, message: str, *, code: str = "fulltext_error", url: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.url = url


class BudgetExceeded(FullTextError):
    """The retrieval request-count or elapsed-time budget was exhausted."""


def _public_url(url: str) -> str:
    parts = urlsplit(str(url))
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise FullTextError("Expected an HTTP(S) URL", code="invalid_url", url=str(url))
    netloc = parts.netloc.rsplit("@", 1)[-1]
    return f"{parts.scheme}://{netloc}{parts.path}{'?' + parts.query if parts.query else ''}"


class PdfHttpClient:
    """Cached, bounded GET for PDF bytes; retries count after the first attempt."""

    def __init__(
        self,
        cache_dir: Path,
        max_requests: int = 80,
        max_seconds: float = 600,
        timeout: float = 60,
        retries: int = 3,
        proxy: str | None = None,
        offline: bool = False,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 0:
            raise ValueError("max_requests must be a non-negative integer")
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
            raise ValueError("retries must be a non-negative integer")
        if not math.isfinite(max_seconds) or max_seconds <= 0:
            raise ValueError("max_seconds must be finite and positive")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_requests = max_requests
        self.max_seconds = max_seconds
        self.timeout = timeout
        self.retries = retries
        self.offline = offline
        self.events: list[dict[str, Any]] = []
        self.request_count = 0
        self.cache_hits = 0
        self._clock = clock
        self._sleep = sleep
        self._deadline = clock() + max_seconds
        self._client = httpx.Client(timeout=timeout, proxy=proxy, trust_env=True, follow_redirects=True)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "PdfHttpClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def _event(self, event: str, public_url: str, **details: Any) -> None:
        self.events.append({"event": event, "method": "GET", "url": public_url,
                            "timestamp": self._timestamp(), **details})

    def _check_budget(self, public_url: str) -> float:
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            self._event("budget_exceeded", public_url, reason="deadline_exceeded")
            raise BudgetExceeded("Elapsed-time budget exhausted", code="deadline_exceeded", url=public_url)
        if self.request_count >= self.max_requests:
            self._event("budget_exceeded", public_url, reason="request_budget_exceeded")
            raise BudgetExceeded("Network-attempt budget exhausted", code="request_budget_exceeded", url=public_url)
        return remaining

    def _cache_paths(self, public_url: str) -> tuple[Path, Path]:
        key = hashlib.sha256(public_url.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.pdf", self.cache_dir / f"{key}.json"

    def _read_cache(self, pdf_path: Path, meta_path: Path, public_url: str) -> dict[str, Any] | None:
        if not pdf_path.is_file() or not meta_path.is_file():
            return None
        try:
            record = json.loads(meta_path.read_text(encoding="utf-8"))
            if record.get("schema_version") != 1 or record.get("url") != public_url or not isinstance(record.get("retrieved_at"), str):
                raise ValueError("Invalid cache record")
        except (OSError, ValueError):
            self._event("cache_invalid", public_url)
            return None
        self.cache_hits += 1
        self._event("cache_hit", public_url, retrieved_at=record["retrieved_at"], cache_key=pdf_path.stem)
        return {"path": pdf_path, "retrieved_at": record["retrieved_at"], "from_cache": True}

    def fetch(self, url: str) -> dict[str, Any]:
        """Download and cache the PDF at ``url``; returns its local path and origin."""
        public_url = _public_url(url)
        pdf_path, meta_path = self._cache_paths(public_url)
        cached = self._read_cache(pdf_path, meta_path, public_url)
        if cached is not None:
            return cached
        if self.offline:
            self._event("offline_cache_miss", public_url, cache_key=pdf_path.stem)
            raise FullTextError("Offline cache miss", code="offline_cache_miss", url=public_url)
        last_error: FullTextError | None = None
        for attempt in range(self.retries + 1):
            self._check_budget(public_url)
            remaining = self._check_budget(public_url)
            self.request_count += 1
            attempted_at = self._clock()
            self._event("request", public_url, attempt=attempt + 1, request_count=self.request_count)
            try:
                response = self._client.get(public_url, timeout=min(self.timeout, remaining))
            except httpx.RequestError as error:
                self._event("request_failed", public_url, error_type=type(error).__name__,
                            attempt=attempt + 1, elapsed_seconds=max(0.0, self._clock() - attempted_at))
                last_error = FullTextError("Network request failed", code="network_error", url=public_url)
                if attempt >= self.retries or self._clock() >= self._deadline:
                    break
                self._sleep(min(2.0 ** min(attempt, 5), 30.0))
                continue
            self._event("response", public_url, status_code=response.status_code, attempt=attempt + 1,
                        elapsed_seconds=max(0.0, self._clock() - attempted_at))
            if self._clock() >= self._deadline:
                raise BudgetExceeded("Elapsed-time budget exhausted", code="deadline_exceeded", url=public_url)
            if response.status_code == 429 or 500 <= response.status_code <= 599:
                last_error = FullTextError(f"Source returned HTTP {response.status_code}",
                                           code=f"http_{response.status_code}", url=public_url)
                if attempt < self.retries:
                    self._sleep(min(2.0 ** min(attempt, 5), 30.0))
                    continue
                break
            if not 200 <= response.status_code <= 299:
                last_error = FullTextError(f"Source returned HTTP {response.status_code}",
                                          code=f"http_{response.status_code}", url=public_url)
                break
            data = response.content
            if not data or data[:4] != b"%PDF":
                self._event("response_not_pdf", public_url, first_bytes=(data[:32]).hex())
                last_error = FullTextError("Response is not a PDF document", code="not_pdf", url=public_url)
                if attempt < self.retries:
                    continue
                break
            self._write(pdf_path, meta_path, public_url, data)
            self._event("cache_write", public_url, cache_key=pdf_path.stem, byte_length=len(data))
            return {"path": pdf_path, "retrieved_at": self._timestamp(), "from_cache": False}
        raise last_error if last_error is not None else FullTextError("Retrieval ended without a PDF", url=public_url)

    def _write(self, pdf_path: Path, meta_path: Path, public_url: str, data: bytes) -> None:
        try:
            with tempfile.NamedTemporaryFile("wb", dir=self.cache_dir, suffix=".tmp", delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(data)
            os.replace(temporary_path, pdf_path)
            record = {"schema_version": 1, "url": public_url, "retrieved_at": self._timestamp(),
                      "byte_length": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False) as temporary:
                temporary_meta = Path(temporary.name)
                json.dump(record, temporary, ensure_ascii=False)
            os.replace(temporary_meta, meta_path)
        except OSError:
            self._event("cache_write_failed", public_url)
            raise FullTextError("Cannot write the PDF cache entry", code="cache_write_failed", url=public_url) from None


class ParsedPage:
    """One extracted page of the actually-read PDF."""

    def __init__(self, number: int, text: str, page_size: tuple[float, float] | None = None) -> None:
        self.number = number
        self.text = text
        self.page_size = page_size


class ParsedPdf:
    """Extracted text by page, plus the version hash of the version that was read."""

    def __init__(self, path: Path, pages: list[ParsedPage], content_sha256: str) -> None:
        self.path = path
        self.pages = pages
        self.content_sha256 = content_sha256

    @property
    def full_text(self) -> str:
        return "\n\n".join(page.text for page in self.pages)


def parse_pdf(path: Path) -> ParsedPdf:
    """Extract each page's text with PyMuPDF; unusable documents raise honestly."""
    try:
        document = _pymupdf().open(str(path))
    except Exception as error:  # PyMuPDF raises a mix of library exceptions.
        raise FullTextError("Cannot open the downloaded PDF", code="pdf_open_failed") from error
    pages: list[ParsedPage] = []
    try:
        if document.needs_pass:
            raise FullTextError("PDF is password-protected", code="pdf_password")
        for number in range(document.page_count):
            page = document.load_page(number)
            sizes = page.rect
            text = page.get_text("text") or ""
            pages.append(ParsedPage(number + 1, text, (float(sizes.width), float(sizes.height))))
    except FullTextError:
        raise
    except Exception as error:
        raise FullTextError("Text extraction failed", code="parse_failed") from error
    finally:
        document.close()
    if not any(page.text.strip() for page in pages):
        raise FullTextError("PDF contains no extractable text", code="parse_empty")
    content_hash = hashlib.sha256(("".join(page.text for page in pages)).encode("utf-8")).hexdigest()
    return ParsedPdf(path, pages, content_hash)


class CitationHit:
    """A plausible citation location: the page and verbatim excerpts."""

    def __init__(self, page_number: int, sentence: str, context: str, excerpt: str, matched_alias: str) -> None:
        self.page_number = page_number
        self.sentence = sentence
        self.context = context
        self.excerpt = excerpt
        self.matched_alias = matched_alias


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def locate_citation(pdf: ParsedPdf, aliases: list[str], author_surnames: list[str] | None = None) -> list[CitationHit]:
    """Locate candidate passages mentioning any target alias.

    Aliases are typically the model/paper short name (e.g. "LGESQL", "StateNet")
    and the exact title. This is a discovery heuristic: the orchestrator still has
    to read the surrounding context and confirm the citation to the target paper.
    """
    terms = [alias for alias in aliases if alias and len(alias.strip()) >= 3]
    surnames = [s for s in (author_surnames or []) if s and len(s.strip()) >= 2 and s.strip().casefold() not in {"chen", "li"}]
    hits: list[CitationHit] = []
    for page in pdf.pages:
        text = page.text
        for term in terms:
            found = _find_term_context(text, term)
            for sentence, ctx, excerpt in found:
                hits.append(CitationHit(page.number, sentence, ctx, excerpt, term))
        for surname in surnames:
            for sentence, ctx, excerpt in _find_term_context(text, surname):
                if _looks_like_author_citation(sentence, surname):
                    hits.append(CitationHit(page.number, sentence, ctx, excerpt, surname))
    seen: set[tuple[int, str]] = set()
    unique: list[CitationHit] = []
    for hit in hits:
        key = (hit.page_number, hit.excerpt)
        if key not in seen:
            seen.add(key)
            unique.append(hit)
    return unique


def _looks_like_author_citation(sentence: str, surname: str) -> bool:
    text = _normalize(sentence)
    surname = surname.strip().casefold()
    return surname in text and ("et al." in text or " et al" in text or "(" in text or ")" in text)


def _find_term_context(text: str, term: str) -> list[tuple[str, str, str]]:
    lower = text.casefold()
    term = term.casefold()
    results: list[tuple[str, str, str]] = []
    start = 0
    while True:
        idx = lower.find(term, start)
        if idx < 0:
            break
        sentence = _sentence_at(text, idx, idx + len(term))
        context = _context_window(text, idx, radius=600)
        excerpt = _context_window(text, idx, radius=200)
        results.append((sentence, context, excerpt))
        start = idx + len(term)
        if len(results) >= 40:
            break
    return results


def _sentence_at(text: str, start: int, end: int) -> str:
    # Sentence delimiter is a closing punctuation mark; newlines inside a sentence
    # (PDF line wrapping) are ordinary whitespace, not boundaries.
    left = -1
    for boundary in (".", "!", "?"):
        left = max(left, text.rfind(boundary, 0, start))
    right = len(text)
    for boundary in (".", "!", "?"):
        candidate = text.find(boundary, end)
        if candidate >= 0:
            right = min(right, candidate)
    return _clean_sentence(text[left + 1: right + 1])


def _context_window(text: str, center: int, radius: int = 600) -> str:
    return text[max(0, center - radius): min(len(text), center + radius)]


def _clean_sentence(raw: str) -> str:
    return " ".join(raw.split())
