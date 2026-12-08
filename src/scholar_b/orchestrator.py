"""Agent decision orchestration: fetch → parse → locate → classify → identity.

This is the "fixed main flow + constrained tool-selection loop" from the shared
plan. The loop is deterministic (rule-based) in the first run: no paid model is
called. Every non-trivial choice — trying an alternate version after a failed
download, widening the context after a too-brief quotation, verifying identity
after locating a citation, or stopping when material is insufficient — is written
to the process log with its trigger, action, decision, reason, result and budget.

Budget model: the whole run shares the client's request/time budget. Each
relation may attempt at most ``semantic_followup_rounds + 1`` candidate versions,
matching "at most two semantic follow-ups per paper" from the shared plan.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .classify import classify_context
from .fulltext import BudgetExceeded, CitationHit, FullTextError, ParsedPdf, PdfHttpClient, locate_citation, parse_pdf
from .identity import build_citer_identity, classify_author_overlap
from .models import Evidence, EvidencePosition, ProcessStep
from scholar_a.consumer import paper_locator

_TARGET_ALIASES: dict[str, list[str]] = {
    "10.18653/v1/2021.acl-long.198": ["LGESQL", "Line Graph Enhanced Text-to-SQL"],
    "10.18653/v1/d18-1299": ["StateNet", "Towards Universal Dialogue State Tracking"],
    "10.1609/aaai.v34i05.6250": ["Schema-Guided", "Schema-guided", "schema-guided"],
    "10.18653/v1/2021.naacl-main.441": ["ShadowGNN", "Graph Projection Neural Network"],
}


def _target_doi(paper_id: str) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", paper_id.strip().casefold())


def _aliases_for(target_paper_id: str, title: str) -> list[str]:
    short = _TARGET_ALIASES.get(_target_doi(target_paper_id), [])
    return list(dict.fromkeys([*short, title.strip()]))


def _rank_candidate(url: str) -> int:
    lower = url.lower()
    if lower.endswith(".pdf"):
        return 0
    if "aclanthology.org" in lower or "aclweb.org" in lower or "arxiv.org/pdf" in lower:
        return 1
    if "arxiv.org" in lower:
        return 2
    return 3


def _candidate_urls(citing: dict[str, Any], locator: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []

    def add(value: str) -> None:
        value = value.strip()
        if value and value not in seen and value.startswith(("http://", "https://")):
            seen.add(value)
            ordered.append(value)

    for url in citing.get("full_text_candidates") or []:
        add(url)
    for url in locator.get("locator_source_urls") or []:
        add(url)
    if locator.get("locator_url"):
        add(locator["locator_url"])
    # arXiv abstract pages resolve to a PDF without a separate metadata hop.
    for url in list(ordered):
        match = re.match(r"^https?://arxiv\.org/abs/(\d+\.\d+)$", url)
        if match:
            add(f"https://arxiv.org/pdf/{match.group(1)}")
    return sorted(ordered, key=_rank_candidate)


@dataclass
class AgentConfig:
    max_requests: int = 80
    max_seconds: float = 600
    retries: int = 3
    proxy: str | None = None
    offline: bool = False
    semantic_followup_rounds: int = 2
    mode: str = "pilot"


@dataclass
class RunSummary:
    mode: str
    relations_attempted: int = 0
    verified: int = 0
    partial: int = 0
    full_text_unavailable: int = 0
    parse_failed: int = 0
    citation_not_located: int = 0
    budget_stopped: int = 0
    not_reviewed: int = 0
    include_in_main: int = 0
    requests_used: int = 0
    cache_hits: int = 0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class Agent:
    """Runs the bounded, traceable evidence loop over A's reading handoff."""

    def __init__(self, package, client: PdfHttpClient, config: AgentConfig | None = None) -> None:
        self.package = package
        self.client = client
        self.config = config or AgentConfig()
        self._step_counter = 0
        self._evidence_counter = 0
        self._steps: list[ProcessStep] = []
        self._representatives = {paper.paper_id: paper for paper in package.representatives}
        self._target_titles = {paper.paper_id: paper.title for paper in package.representatives}
        self._citing_by_key = {(row.target_paper_id, row.citing_id): row for row in package.reading_queue}

    # -- process-log helpers -------------------------------------------------
    def _log(self, *, target_paper_id: str | None, citing_id: str | None, trigger: str,
             action: str, decision: str, reason: str, result: dict[str, Any] | None = None,
             budget: dict[str, Any] | None = None, evidence_id: str | None = None,
             stop_reason: str | None = None, limitation: str | None = None) -> None:
        self._step_counter += 1
        self._steps.append(ProcessStep(
            step_id=f"S{self._step_counter:03d}", timestamp=datetime.now(UTC),
            target_paper_id=target_paper_id, citing_id=citing_id, evidence_id=evidence_id,
            trigger=trigger, action=action, decision=decision, reason=reason,
            result=result or {}, budget=budget or {}, stop_reason=stop_reason, limitation=limitation,
        ))

    def _next_evidence_id(self) -> str:
        self._evidence_counter += 1
        return f"E{self._evidence_counter:02d}"

    def _budget_snapshot(self) -> dict[str, Any]:
        return {"requests_used": self.client.request_count, "cache_hits": self.client.cache_hits,
                "max_followup_rounds": self.config.semantic_followup_rounds}

    # -- per-relation loop ---------------------------------------------------
    def run_relation(self, citing) -> Evidence:
        target_paper_id = citing.target_paper_id
        citing_id = citing.citing_id
        aliases = _aliases_for(target_paper_id, self._target_titles.get(target_paper_id, ""))
        target_authors = [author.model_dump() for author in self._representatives[target_paper_id].authors]
        citing_authors = [author.model_dump() for author in citing.authors]
        identity = build_citer_identity(citing_authors)
        overlap = classify_author_overlap(target_authors, citing_authors)
        locator = self._locator(target_paper_id, citing_id)
        base = Evidence(
            paper_id=target_paper_id, citing_id=citing_id, source_paper_id=citing.paper_id,
            source_run_id=self.package.run_id, citer_identity=identity, author_overlap=overlap,
        )

        if not citing.full_text_candidates:
            self._log(target_paper_id=target_paper_id, citing_id=citing_id,
                      trigger="full_text_candidates_empty", action="stop_unknown",
                      decision="no_fetch_attempt",
                      reason="A's record carries no HTTP(S) full-text candidate URL",
                      result={"candidates": []}, stop_reason="No full-text candidate; purpose unknown, not negative")
            return base.with_updates(
                check_status="full_text_unavailable", relation_verified=False,
                unknown_reason="No full-text candidate URL was available to fetch",
            )

        located_hit: CitationHit | None = None
        read_url: str | None = None
        read_pdf: ParsedPdf | None = None
        fetched_any = False
        last_error: str | None = None
        max_attempts = self.config.semantic_followup_rounds + 1
        attempts = 0
        for candidate in _candidate_urls(citing.model_dump(), locator):
            if located_hit is not None or attempts >= max_attempts:
                break
            attempts += 1
            outcome, hit, url, pdf = self._fetch_parse_locate(citing, candidate, aliases)
            if outcome.get("stop") == "budget_stopped":
                self._log(target_paper_id=target_paper_id, citing_id=citing_id,
                          trigger="budget_exhausted", action="stop", decision="budget_stopped",
                          reason=outcome["reason"], result=outcome, budget=self._budget_snapshot(),
                          stop_reason="budget_stopped")
                return base.with_updates(
                    check_status="budget_stopped", relation_verified=None,
                    unknown_reason="Stopped by the retrieval budget before completing the check",
                )
            if hit is not None and url is not None and pdf is not None:
                located_hit, read_url, read_pdf = hit, url, pdf
                break
            fetched_any = fetched_any or bool(outcome.get("fetched"))
            last_error = outcome.get("reason")
        if attempts >= max_attempts and located_hit is None:
            last_error = last_error or f"Citation not located within the bounded {max_attempts} version attempts"

        if located_hit is None or read_url is None or read_pdf is None:
            status = "citation_not_located" if fetched_any else "full_text_unavailable"
            reason = last_error or "Citation passage not located in any fetched version"
            self._log(target_paper_id=target_paper_id, citing_id=citing_id,
                      trigger="citation_unresolved", action="stop_unknown",
                      decision="refuse_forced_classification", reason=reason,
                      result={"candidate_urls": _candidate_urls(citing.model_dump(), locator),
                              "fetched_any": fetched_any, "last_error": last_error},
                      stop_reason="Unable to locate or obtain the citation; purpose unknown, not negative")
            return base.with_updates(
                check_status=status, relation_verified=False, unknown_reason=reason,
            )

        section = _guess_section(located_hit, read_pdf)
        # Sentence-first classification; widen to the context window only when the
        # sentence alone yields no signal. That escalation is the "expand_context"
        # decision and is recorded below.
        classification = classify_context(located_hit.sentence, section_header=section, aliases=aliases)
        scope = "citation_sentence"
        if classification.labels is None:
            self._log(target_paper_id=target_paper_id, citing_id=citing_id,
                      trigger="citation_amount_too_brief_or_unspecific", action="expand_context",
                      decision="widen_reading_window",
                      reason="The located sentence alone did not support a label; widening to the surrounding passage",
                      result={"sentence": located_hit.sentence[:200]},
                      budget=self._budget_snapshot())
            classification = classify_context(located_hit.context, section_header=section, aliases=aliases)
            scope = "citation_context"
        evidence_id = self._next_evidence_id()
        self._log(target_paper_id=target_paper_id, citing_id=citing_id, evidence_id=evidence_id,
                  trigger="citation_located", action="classify",
                  decision="classify_citation_intent",
                  reason="Classified the located passage into the agreed label set",
                  result={"labels": classification.labels, "unknown_reason": classification.unknown_reason,
                          "rationale": classification.rationale, "page": located_hit.page_number},
                  budget=self._budget_snapshot())
        return base.with_updates(
            evidence_id=evidence_id, check_status="partial", relation_verified=True,
            labels=classification.labels, unknown_reason=classification.unknown_reason,
            include_in_main=None, quote=" ".join(located_hit.excerpt.split()),
            context_summary=" ".join(located_hit.context.split())[:600],
            position=EvidencePosition(pdf_page=located_hit.page_number, section=section or None),
            version=_describe_version(read_url), check_scope=scope, source_url=read_url,
            notes="Deterministic-rule classification retained as a proposed, not final, human judgment.",
        )

    def _fetch_parse_locate(self, citing, candidate: str, aliases: list[str]):
        try:
            download = self.client.fetch(candidate)
            self._log(target_paper_id=citing.target_paper_id, citing_id=citing.citing_id,
                      trigger="citation_needs_body_text", action="fetch",
                      decision=f"fetch {candidate}",
                      reason="Full text required to locate and read the citation passage",
                      result={"path": str(download["path"]), "from_cache": download["from_cache"]},
                      budget=self._budget_snapshot())
            pdf = parse_pdf(download["path"])
            hits = locate_citation(pdf, aliases)
            if hits:
                self._log(target_paper_id=citing.target_paper_id, citing_id=citing.citing_id,
                          trigger="citation_located", action="locate_citation",
                          decision="use_first_verifiable_hit",
                          reason="Target alias found verbatim in fetched full text",
                          result={"page": hits[0].page_number, "excerpt": hits[0].sentence[:200],
                                  "hit_count": len(hits), "candidate_url": candidate},
                          budget=self._budget_snapshot())
                return {"fetched": True, "located": True}, hits[0], candidate, pdf
            self._log(target_paper_id=citing.target_paper_id, citing_id=citing.citing_id,
                      trigger="citation_not_found_in_this_version", action="locate_citation",
                      decision="try_next_version",
                      reason="No target alias surfaced in this version; trying another public version",
                      result={"page_count": len(pdf.pages), "candidate_url": candidate},
                      budget=self._budget_snapshot())
            return {"fetched": True, "located": False}, None, None, None
        except BudgetExceeded as error:
            return {"stop": "budget_stopped", "reason": str(error)}, None, None, None
        except FullTextError as error:
            self._log(target_paper_id=citing.target_paper_id, citing_id=citing.citing_id,
                      trigger="retrieval_failed", action="fetch_alternate_version",
                      decision="try_alternate_public_version",
                      reason=f"{error.code}; searching for another open version",
                      result={"candidate_url": candidate, "error_code": error.code},
                      budget=self._budget_snapshot())
            return {"fetched": False, "reason": error.code}, None, None, None

    def _locator(self, target_paper_id: str, citing_id: str) -> dict[str, Any]:
        try:
            located = paper_locator(self.package, target_paper_id, citing_id)
        except Exception:
            return {"locator_url": None, "locator_source_urls": []}
        return {"locator_url": located.get("locator_url"),
                "locator_source_urls": located.get("locator_source_urls") or []}

    # -- queue-level run -----------------------------------------------------
    def run(self, mode: str = "pilot") -> tuple[list[Evidence], list[ProcessStep], RunSummary]:
        if mode == "pilot":
            queue = self.package.pilot_queue
        elif mode == "full":
            queue = self.package.reading_queue
        else:
            raise ValueError("mode must be pilot or full")
        produced: dict[tuple[str, str], Evidence] = {}
        for citing in queue:
            produced[(citing.target_paper_id, citing.citing_id)] = self.run_relation(citing)
        ordered: list[Evidence] = []
        for row in self.package.review_template:
            key = (row.target_paper_id, row.citing_id)
            ordered.append(produced.get(key) or self._unreviewed(row))
        summary = self._summarise(ordered, len(queue))
        return ordered, self._steps, summary

    def _unreviewed(self, row) -> Evidence:
        citing = self._citing_by_key.get((row.target_paper_id, row.citing_id))
        identity = build_citer_identity([a.model_dump() for a in citing.authors]) if citing else build_citer_identity([])
        return Evidence(
            paper_id=row.target_paper_id, citing_id=row.citing_id,
            source_paper_id=row.paper_id, source_run_id=row.source_run_id,
            check_status=None, labels=None, unknown_reason="Not reviewed yet",
            relation_verified=None, include_in_main=None, citer_identity=identity,
        )

    def _summarise(self, records: Sequence[Evidence], attempted: int) -> RunSummary:
        summary = RunSummary(mode=self.config.mode, relations_attempted=attempted)
        for record in records:
            if record.check_status is None:
                summary.not_reviewed += 1
            elif record.check_status == "verified":
                summary.verified += 1
            elif record.check_status == "partial":
                summary.partial += 1
            elif record.check_status == "full_text_unavailable":
                summary.full_text_unavailable += 1
            elif record.check_status == "parse_failed":
                summary.parse_failed += 1
            elif record.check_status == "citation_not_located":
                summary.citation_not_located += 1
            elif record.check_status == "budget_stopped":
                summary.budget_stopped += 1
            if record.include_in_main is True:
                summary.include_in_main += 1
        summary.requests_used = self.client.request_count
        summary.cache_hits = self.client.cache_hits
        return summary


def _guess_section(hit: CitationHit, pdf: ParsedPdf) -> str:
    if hit.page_number <= len(pdf.pages):
        probe = pdf.pages[hit.page_number - 1].text[:2000].casefold()
        for label in ("related work", "experiments", "method", "approach", "results"):
            if label in probe:
                return "related_work" if label == "related work" else label
    return ""


def _describe_version(url: str) -> str:
    if "arxiv.org" in url:
        match = re.search(r"arxiv\.org/.*?(\d{4}\.\d{4,5})", url)
        return f"arXiv {match.group(1)} PDF" if match else "arXiv PDF"
    if "aclanthology.org" in url or "aclweb.org" in url:
        return "ACL Anthology PDF"
    return url
