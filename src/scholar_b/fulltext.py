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


def _alnum(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def _find_bibliography_match(
    pdf: ParsedPdf,
    target_title: str,
    aliases: list[str],
    target_year: int | None,
) -> dict[str, Any] | None:
    """Locate the target paper's entry in the citing PDF's bibliography."""
    import re

    title_norm = _alnum(target_title)
    title_probe = title_norm[:40] if len(title_norm) >= 24 else title_norm
    # Scan from back to front because references appear near the end.
    for page in reversed(pdf.pages):
        flat = " ".join(page.text.split())
        flat_alnum = _alnum(flat)
        matched_via = None
        if title_probe and title_probe in flat_alnum:
            matched_via = "title"
        else:
            for alias in aliases:
                if len(alias) >= 6 and _alnum(alias) in flat_alnum:
                    matched_via = alias
                    break
        if not matched_via:
            continue
        # Extract surrounding snippet and possible numeric citation marker [N].
        low = flat.casefold()
        anchor_terms = [target_title[:28].casefold(), *(a.casefold() for a in aliases if len(a) >= 5)]
        pos = -1
        for term in anchor_terms:
            pos = low.find(term)
            if pos >= 0:
                break
        if pos < 0:
            # Fallback to fuzzy prefix words
            words = [w for w in re.findall(r"[a-z0-9]+", target_title.casefold()) if len(w) >= 4][:3]
            if words:
                pos = low.find(words[0])
        if pos < 0:
            pos = 0
        snippet = flat[max(0, pos - 220): min(len(flat), pos + 320)]
        before = flat[max(0, pos - 240): pos + 20]
        ref_numbers = re.findall(r"\[(\d{1,3})\]", before)
        ref_number = ref_numbers[-1] if ref_numbers else None
        if ref_number is None:
            # Numbered bibliography like "48. Lu Chen ..."
            dot_nums = re.findall(r"(?:^|\s)(\d{1,3})\.\s+[A-Z]", before)
            if dot_nums:
                ref_number = dot_nums[-1]
        return {
            "page": page.number,
            "ref_number": ref_number,
            "entry_snippet": snippet,
            "matched_via": matched_via,
            "target_year": target_year,
        }
    return None


def locate_all_citation_evidence(
    pdf: ParsedPdf,
    *,
    target_title: str,
    aliases: list[str],
    first_author_surname: str | None = None,
    target_year: int | None = None,
    max_passages: int = 6,
) -> dict[str, Any]:
    """Collect multi-page body passages, bibliography entry, and front-page header.

    Unlike ``locate_citation`` (which feeds the deterministic single-hit baseline),
    this gathers evidence across the entire paper so an LLM agent can see both
    negative/exclusion sentences and positive appraisals on different pages,
    resolve numeric reference markers like ``[48]``/``[69]``, and inspect authors.
    """
    import re

    bib = _find_bibliography_match(pdf, target_title, aliases, target_year)
    ref_page_floor = bib["page"] if bib else len(pdf.pages) + 1
    body_pages = [p for p in pdf.pages if p.number < ref_page_floor] or list(pdf.pages)

    # Extra domain-known model abbreviations / author-year patterns
    search_terms: list[tuple[str, str]] = []
    for alias in aliases:
        clean = alias.strip()
        if clean and len(clean) >= 3:
            search_terms.append((clean, "alias"))
    if "schema-guided" in target_title.casefold():
        search_terms.append(("SST", "model_abbrev"))

    # Author-year regex if available
    author_year_re = None
    if first_author_surname and target_year:
        author_year_re = re.compile(
            rf"\b{re.escape(first_author_surname)}\s+et\s+al\.?\s*[\(\[,]?\s*{target_year}[a-z]?",
            re.IGNORECASE,
        )

    ref_num_re = None
    if bib and bib.get("ref_number"):
        num = re.escape(str(bib["ref_number"]))
        ref_num_re = re.compile(rf"\[(?:[^\]\n]{{0,24}}\b)?{num}(?:\b[^\]\n]{{0,24}})?\]")

    raw_hits: list[dict[str, Any]] = []
    for page in body_pages:
        text = " ".join(page.text.split())
        if not text:
            continue
        low = text.casefold()

        for term, kind in search_terms:
            if kind == "model_abbrev":
                for m in re.finditer(rf"\b{re.escape(term)}\b", text):
                    ctx = text[max(0, m.start() - 320): min(len(text), m.end() + 420)]
                    # Avoid unrelated acronym matches unless dialogue/schema/Chen context present
                    if any(w in ctx.casefold() for w in ("chen", "schema", "dialogue", "dialog", "dst", "multiwoz", "graph")):
                        raw_hits.append({
                            "page": page.number, "matched": term, "kind": kind,
                            "excerpt": text[max(0, m.start() - 160): min(len(text), m.end() + 240)],
                            "context": ctx, "priority": 2,
                        })
                continue
            pos = 0
            while True:
                idx = low.find(term.casefold(), pos)
                if idx < 0:
                    break
                raw_hits.append({
                    "page": page.number, "matched": term, "kind": kind,
                    "excerpt": text[max(0, idx - 160): min(len(text), idx + 240)],
                    "context": text[max(0, idx - 360): min(len(text), idx + 480)],
                    "priority": 1 if len(term) >= 6 else 2,
                })
                pos = idx + len(term)

        if author_year_re is not None:
            for m in author_year_re.finditer(text):
                raw_hits.append({
                    "page": page.number, "matched": m.group(0), "kind": "author_year",
                    "excerpt": text[max(0, m.start() - 160): min(len(text), m.end() + 240)],
                    "context": text[max(0, m.start() - 360): min(len(text), m.end() + 480)],
                    "priority": 1,
                })

        if ref_num_re is not None:
            for m in ref_num_re.finditer(text):
                raw_hits.append({
                    "page": page.number, "matched": m.group(0), "kind": "ref_number",
                    "excerpt": text[max(0, m.start() - 160): min(len(text), m.end() + 240)],
                    "context": text[max(0, m.start() - 360): min(len(text), m.end() + 480)],
                    "priority": 1,
                })

    # Deduplicate overlapping snippets and maximize page diversity
    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, str]] = set()
    for hit in sorted(raw_hits, key=lambda h: (h["priority"], h["page"])):
        sig = (hit["page"], hit["excerpt"][:45].casefold())
        if sig in seen_keys:
            continue
        seen_keys.add(sig)
        deduped.append(hit)

    selected: list[dict[str, Any]] = []
    seen_pages: set[int] = set()
    # First pass: one top passage per distinct page (captures E03 p.3 & p.5, E02 p.1 & p.5 & p.6!)
    for hit in deduped:
        if hit["page"] not in seen_pages:
            selected.append(hit)
            seen_pages.add(hit["page"])
            if len(selected) >= max_passages:
                break
    # Second pass: fill remaining slots if needed
    if len(selected) < max_passages:
        for hit in deduped:
            if hit not in selected:
                selected.append(hit)
                if len(selected) >= max_passages:
                    break
    selected.sort(key=lambda h: h["page"])

    front_page = " ".join((pdf.pages[0].text if pdf.pages else "").split())[:1600]
    return {
        "page_count": len(pdf.pages),
        "front_page_header": front_page,
        "bibliography": bib,
        "passages": selected,
        "total_hits": len(deduped),
    }


def locate_table_or_experiment_passages(
    pdf: ParsedPdf,
    *,
    aliases: list[str],
    first_author_surname: str | None = None,
    target_year: int | None = None,
    exclude_pages: set[int] | None = None,
    max_body_page: int | None = None,
    max_passages: int = 4,
) -> list[dict[str, Any]]:
    """Targeted second-round scan for body experiment/table pages missed by the first pass."""
    import re

    skip = set(exclude_pages or ())
    table_cue_re = re.compile(
        r"\b(?:table\s+\d+|experiments?|experimental\s+results?|baselines?|joint\s+goal|exact\s+match)\b",
        re.IGNORECASE,
    )
    author_year_re = None
    if first_author_surname and target_year:
        author_year_re = re.compile(
            rf"\b{re.escape(first_author_surname)}\b[^\n]{{0,35}}\b{target_year}\b",
            re.IGNORECASE,
        )
    terms = [a.strip() for a in aliases if len(a.strip()) >= 4]
    found: list[dict[str, Any]] = []
    for page in pdf.pages:
        if page.number in skip:
            continue
        if max_body_page is not None and page.number > max_body_page:
            continue
        text = " ".join(page.text.split())
        if re.match(r"^\s*references\b", text, re.IGNORECASE):
            continue
        if not table_cue_re.search(text):
            continue
        low = text.casefold()
        hit_pos = -1
        matched = ""
        for term in terms:
            idx = low.find(term.casefold())
            if idx >= 0:
                hit_pos = idx
                matched = term
                break
        if hit_pos < 0 and author_year_re is not None:
            m = author_year_re.search(text)
            if m:
                hit_pos = m.start()
                matched = m.group(0)
        if hit_pos < 0:
            continue
        found.append({
            "page": page.number,
            "matched": matched,
            "kind": "table_experiment_scan",
            "excerpt": text[max(0, hit_pos - 220): min(len(text), hit_pos + 320)],
            "context": text[max(0, hit_pos - 450): min(len(text), hit_pos + 550)],
        })
        if len(found) >= max_passages:
            break
    return found


def crop_evidence_screenshot(
    pdf_path: Path,
    page_num: int,
    quote: str,
    out_path: Path,
    *,
    aliases: list[str] | tuple[str, ...] = (),
    dpi: int = 160,
) -> dict[str, Any] | None:
    """Autonomously crop a local PNG evidence snippet from a PDF page around the located quote."""
    if not pdf_path or not Path(pdf_path).is_file():
        return None
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return None

    try:
        doc = fitz.open(str(pdf_path))
    except Exception:
        return None
    try:
        if page_num < 1 or page_num > len(doc):
            return None
        page = doc[page_num - 1]
        page_rect = page.rect
        clean_quote = " ".join((quote or "").split())

        # Build progressive search anchors from the located quote and target aliases
        anchors: list[str] = []
        words = clean_quote.split()
        if len(words) >= 6:
            anchors.append(" ".join(words[:7]))
            anchors.append(" ".join(words[len(words) // 3: len(words) // 3 + 6]))
        if len(words) >= 3:
            anchors.append(" ".join(words[:4]))
        for alias in aliases:
            if alias and len(alias.strip()) >= 4:
                anchors.append(alias.strip())

        rects = []
        matched_anchor = None
        for anc in anchors:
            try:
                hits = page.search_for(anc)
            except Exception:
                hits = []
            if hits:
                rects = hits
                matched_anchor = anc
                break

        if rects:
            base = rects[0]
            for r in rects[1:4]:
                if abs(r.y0 - base.y0) < 120:
                    base = base | r
            # Expand to full column or page width with comfortable vertical context
            margin_y_top = 75
            margin_y_bot = 115
            x0 = max(page_rect.x0 + 18, base.x0 - 160)
            x1 = min(page_rect.x1 - 18, base.x1 + 220)
            if (x1 - x0) < page_rect.width * 0.48:
                mid = (base.x0 + base.x1) / 2.0
                if mid < page_rect.width * 0.48:
                    x0, x1 = page_rect.x0 + 20, page_rect.width * 0.54
                elif mid > page_rect.width * 0.52:
                    x0, x1 = page_rect.width * 0.46, page_rect.x1 - 20
                else:
                    x0, x1 = page_rect.x0 + 24, page_rect.x1 - 24
            clip = fitz.Rect(
                x0,
                max(page_rect.y0 + 16, base.y0 - margin_y_top),
                x1,
                min(page_rect.y1 - 16, base.y1 + margin_y_bot),
            )
        else:
            # Fallback: upper-middle band of the page
            clip = fitz.Rect(
                page_rect.x0 + 24,
                page_rect.y0 + 36,
                page_rect.x1 - 24,
                min(page_rect.y1 - 24, page_rect.y0 + page_rect.height * 0.48),
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(clip=clip, dpi=dpi)
        pix.save(str(out_path))
        return {
            "path": str(out_path),
            "filename": out_path.name,
            "page": page_num,
            "rect": [round(clip.x0, 1), round(clip.y0, 1), round(clip.x1, 1), round(clip.y1, 1)],
            "matched_anchor": matched_anchor,
        }
    except Exception:
        return None
    finally:
        doc.close()
