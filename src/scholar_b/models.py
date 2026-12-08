"""Versioned, validated file contracts for the B evidence and process outputs.

The formal ``evidence.json`` is *not* member A's worksheet: its ``paper_id`` is the
target paper id (the worksheet's ``target_paper_id``) while the original citing
record id is retained as ``source_paper_id`` for traceability. A judgment is only
attached to a record when full text, citation location and intent were actually
established; unavailable or failed checks keep ``unknown_reason`` and never enter
main conclusions.
"""

from __future__ import annotations

from pydantic import AwareDatetime, Field, StrictBool, StrictInt, field_validator, model_validator

from .enums import (
    AUTHOR_OVERLAP_STATES,
    CHECK_SCOPE_LEVELS,
    CHECK_STATUSES,
    CITATION_LABELS,
    DISAMBIGUATION_STATUSES,
    HONOR_REVIEW_STATUSES,
    TEMPORAL_CONTEXT,
)

from scholar_a.models import Envelope, StrictModel


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


class EvidencePosition(StrictModel):
    """Exact location of the quoted passage in the actually-read version.

    ``pdf_page`` is 1-based file order; ``printed_page`` is the separately recorded
    printed pagination and must never be substituted for ``pdf_page``.
    """

    pdf_page: StrictInt | None = Field(default=None, ge=1)
    printed_page: str | StrictInt | None = None
    section: str | None = None
    note: str | None = None


class HonorRecord(StrictModel):
    """One independently verified honor; verification is separate from identity."""

    title: str = Field(min_length=1)
    organization: str = Field(min_length=1)
    year: int | None = None
    temporal_context: str = Field(default="unknown")
    verified: StrictBool = False
    evidence_url: str | None = None
    note: str | None = None

    @field_validator("temporal_context")
    @classmethod
    def _temporal(cls, value):
        if value not in TEMPORAL_CONTEXT:
            raise ValueError("temporal_context must use an agreed value")
        return value

    @model_validator(mode="after")
    def _verified_honor_needs_source_and_year(self):
        if self.verified and (not _nonblank(self.evidence_url) or self.year is None):
            raise ValueError("A verified honor requires an official evidence_url and an award year")
        return self


class CiterIdentity(StrictModel):
    """Citing authors' identity, honors and disambiguation, kept apart from intent.

    A scholar's presence in the byline is never treated as that scholar's personal
    appraisal of the target paper; ``author_overlap`` is therefore recorded on the
    evidence record, not here.
    """

    author_names: list[str] = Field(default_factory=list)
    institutions: list[str] = Field(default_factory=list)
    disambiguation_status: str = Field(default="unknown")
    disambiguation_note: str | None = None
    honors_review_status: str = Field(default="not_started")
    honors: list[HonorRecord] = Field(default_factory=list)
    note: str | None = None

    @field_validator("disambiguation_status")
    @classmethod
    def _disambiguation(cls, value):
        if value not in DISAMBIGUATION_STATUSES:
            raise ValueError("disambiguation_status must use an agreed value")
        return value

    @field_validator("honors_review_status")
    @classmethod
    def _honors_status(cls, value):
        if value not in HONOR_REVIEW_STATUSES:
            raise ValueError("honors_review_status must use an agreed value")
        return value

    @model_validator(mode="after")
    def _verified_honors_require_review(self):
        if any(honor.verified for honor in self.honors) and self.honors_review_status not in {"verified", "partial"}:
            raise ValueError("Verified honors require honors_review_status verified or partial")
        return self


class Evidence(StrictModel):
    """A single traced judgment for one (target paper, citing paper) relation.

    ``labels`` is nullable and multi-label; ``null`` with a non-empty
    ``unknown_reason`` means "purpose unknown". Failed checks never receive labels
    and never enter main conclusions.
    """

    evidence_id: str | None = None
    paper_id: str = Field(min_length=1)          # target paper id
    citing_id: str = Field(min_length=1)          # citing paper identifier
    source_paper_id: str = Field(min_length=1)    # A's original CitingPaper.paper_id
    source_run_id: str = Field(min_length=1)
    check_status: str | None = None
    relation_verified: StrictBool | None = None
    labels: list[str] | None = None
    unknown_reason: str | None = None
    include_in_main: StrictBool | None = None
    inclusion_reason: str | None = None
    quote: str | None = None
    context_summary: str | None = None
    position: EvidencePosition = Field(default_factory=EvidencePosition)
    version: str | None = None
    check_scope: str | None = None
    source_url: str | None = None
    citer_identity: CiterIdentity = Field(default_factory=CiterIdentity)
    author_overlap: str | None = None
    chronology_status: str | None = None
    chronology_note: str | None = None
    reviewer: str | None = None
    reviewed_at: AwareDatetime | None = None
    notes: str | None = None

    @field_validator("paper_id", "citing_id", "source_paper_id", "source_run_id", "evidence_id")
    @classmethod
    def _exact_ids(cls, value):
        if value is not None and (not _nonblank(value) or value != value.strip()):
            raise ValueError("Identifiers must be non-empty and must not require whitespace normalization")
        return value

    @field_validator("check_status")
    @classmethod
    def _check(cls, value):
        if value is not None and value not in CHECK_STATUSES:
            raise ValueError("check_status must use the agreed enum or null")
        return value

    @field_validator("labels")
    @classmethod
    def _labels(cls, value):
        if value is not None:
            if not value or len(set(value)) != len(value) or any(label not in CITATION_LABELS for label in value):
                raise ValueError("labels must be unique agreed labels; use null for unknown, not an empty list")
        return value

    @field_validator("check_scope")
    @classmethod
    def _scope(cls, value):
        if value is not None and (not _nonblank(value) or value not in CHECK_SCOPE_LEVELS):
            raise ValueError("check_scope must be an agreed scope level or null")
        return value

    @field_validator("author_overlap")
    @classmethod
    def _overlap(cls, value):
        if value is not None and value not in AUTHOR_OVERLAP_STATES:
            raise ValueError("author_overlap must use an agreed value or null")
        return value

    @model_validator(mode="after")
    def _honest_state(self):
        failed = {"full_text_unavailable", "parse_failed", "citation_not_located"}
        if self.labels is None and self.check_status is not None and not _nonblank(self.unknown_reason):
            raise ValueError("An attempted check with unknown labels requires a non-empty unknown_reason")
        if self.check_status in failed:
            if self.labels is not None or self.include_in_main is True:
                raise ValueError("Failed checks must retain unknown labels and cannot enter main conclusions")
        if self.include_in_main is True:
            if self.check_status not in {"verified", "partial"} or self.relation_verified is not True:
                raise ValueError("include_in_main=true requires check_status verified/partial and relation_verified=true")
            if not self.labels or not _nonblank(self.inclusion_reason):
                raise ValueError("include_in_main=true requires known labels and a non-empty inclusion_reason")
        if self.check_status in {"verified", "partial"}:
            for name in ("evidence_id", "quote", "version", "check_scope", "source_url"):
                if not _nonblank(getattr(self, name)):
                    raise ValueError(f"{self.check_status} requires a non-empty {name}")
            if self.position.pdf_page is None and not _nonblank(self.position.section):
                raise ValueError(f"{self.check_status} requires pdf_page >= 1 or a non-empty section")
        elif self.evidence_id is not None:
            raise ValueError("evidence_id is assigned only to verified or partial evidence records")
        if self.check_status == "verified" and self.relation_verified is not True:
            raise ValueError("verified requires relation_verified=true")
        return self

    def joint_key(self) -> tuple[str, str]:
        return self.paper_id, self.citing_id

    def with_updates(self, **fields) -> "Evidence":
        """Return a revalidated copy; ``model_copy`` alone skips validators."""
        return Evidence.model_validate({**self.model_dump(), **fields})


class ProcessStep(StrictModel):
    """One evidence-triggered decision: trigger, action, reason, result, budget."""

    step_id: str = Field(min_length=1)
    timestamp: AwareDatetime
    target_paper_id: str | None = None
    citing_id: str | None = None
    evidence_id: str | None = None
    trigger: str = Field(min_length=1)
    action: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    result: dict = Field(default_factory=dict)
    budget: dict = Field(default_factory=dict)
    stop_reason: str | None = None
    limitation: str | None = None

    def with_updates(self, **fields) -> "ProcessStep":
        """Return a revalidated copy; ``model_copy`` alone skips validators."""
        return ProcessStep.model_validate({**self.model_dump(), **fields})
