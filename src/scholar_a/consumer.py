"""Offline consumption of A's frozen handoff and B's review worksheet.

This validates structure, identity scope and declared review state. It does not
validate quotation fidelity, citation semantics, author honors or a formal B
evidence schema. No environment file is loaded and no network request is made.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator, model_validator

from .handoff import (HandoffError, _AGREED_ALLOCATIONS, _CHECK_STATUSES, _LGESQL_DOI, _REVIEW_LABELS,
                      _doi_identifier, _read_metadata_supplements as _read_supplement_envelope)
from .models import CitingPaper, Envelope, Paper, Scholar


class ConsumerError(ValueError):
    """A local handoff or returned worksheet violates its contract."""


EvidenceValue = str | dict[str, Any] | list[dict[str, Any]] | None


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        return False


class HonorsWorksheet(BaseModel):
    """Preserve the existing separate honors worksheet without judging honors."""
    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=1)
    author_id: str | None
    author_name: str | None
    honor: str | None
    verified: StrictBool | None
    evidence: EvidenceValue
    quote: str | None
    page: str | StrictInt | None
    url: str | None


class ReviewWorksheet(BaseModel):
    """The exported working row, explicitly not the formal B evidence model.

    All exported fields remain required, even when nullable. ``status`` is an
    auxiliary workflow description; only its existing not_started convention
    is constrained here. The shared check_status/labels enums come from the
    handoff exporter, rather than a separate taxonomy.
    """
    model_config = ConfigDict(extra="forbid")

    source_run_id: str
    target_paper_id: str
    citing_id: str
    paper_id: str
    evidence_id: str | None
    status: str
    check_status: str | None
    labels: list[str] | None
    unknown_reason: str | None
    include_in_main: StrictBool | None
    inclusion_reason: str | None
    relation_verified: StrictBool | None
    full_text_status: str
    version: str | None
    check_scope: str | None
    author_overlap: str | None
    evidence: EvidenceValue
    quote: str | None
    pdf_page: StrictInt | None = Field(ge=1)
    printed_page: str | StrictInt | None
    section: str | None
    context_summary: str | None
    url: str | None
    notes: str | None
    reviewer: str | None
    reviewed_at: AwareDatetime | None
    chronology_check_required: StrictBool
    chronology_status: str
    chronology_evidence: EvidenceValue
    citer_honors_review: HonorsWorksheet

    @field_validator("source_run_id", "target_paper_id", "citing_id", "paper_id", "evidence_id")
    @classmethod
    def exact_identifiers(cls, value):
        if value is not None and (not _nonblank(value) or value != value.strip()):
            raise ValueError("Identifiers must be non-empty and must not require whitespace normalization")
        return value

    @field_validator("status", "full_text_status", "chronology_status")
    @classmethod
    def nonempty_status(cls, value):
        if not _nonblank(value) or value != value.strip():
            raise ValueError("Workflow status must be non-empty without surrounding whitespace")
        return value

    @field_validator("check_status")
    @classmethod
    def agreed_check_status(cls, value):
        if value is not None and value not in _CHECK_STATUSES:
            raise ValueError("check_status must use the agreed handoff enum or null")
        return value

    @field_validator("labels")
    @classmethod
    def agreed_labels(cls, value):
        if value is not None:
            if not value or len(set(value)) != len(value) or any(item not in _REVIEW_LABELS for item in value):
                raise ValueError("labels must be unique agreed labels; use null for unknown, not an empty list")
        return value

    @model_validator(mode="after")
    def declared_state_is_consistent(self):
        if self.labels is None and not _nonblank(self.unknown_reason):
            raise ValueError("Unknown labels require a non-empty unknown_reason")
        if self.status == "not_started":
            fields = ("check_status", "labels", "evidence_id", "quote", "evidence", "version", "check_scope",
                      "pdf_page", "printed_page", "section", "context_summary", "url", "include_in_main", "relation_verified")
            if any(getattr(self, name) is not None for name in fields):
                raise ValueError("not_started rows must keep check_status, labels, judgments and evidence null")
        no_full_text = self.check_status == "full_text_unavailable" or self.full_text_status in {"unavailable", "full_text_unavailable"}
        if no_full_text and (self.labels is not None or self.check_status == "verified"):
            raise ValueError("Unavailable full text must retain unknown labels and cannot be marked verified")
        if self.check_status in {"full_text_unavailable", "parse_failed", "citation_not_located"}:
            if self.labels is not None or self.include_in_main is True:
                raise ValueError("Failed full-text, parsing or citation-location checks must retain unknown labels and cannot enter main conclusions")
        if self.include_in_main is True:
            if self.relation_verified is not True or self.check_status not in {"verified", "partial"}:
                raise ValueError("include_in_main=true requires relation_verified=true and check_status verified or partial")
            if not self.labels or not _nonblank(self.inclusion_reason):
                raise ValueError("include_in_main=true requires known labels and a non-empty inclusion_reason")
        if self.check_status == "verified" or self.include_in_main is True:
            for name in ("evidence_id", "quote", "version", "check_scope", "url"):
                if not _nonblank(getattr(self, name)):
                    raise ValueError(f"verified or main inclusion requires non-empty {name}")
            if not _http_url(self.url):
                raise ValueError("verified or main inclusion requires an HTTP(S) source URL")
            if self.pdf_page is None and not _nonblank(self.section):
                raise ValueError("verified or main inclusion requires pdf_page >= 1 or a non-empty section")
        return self


@dataclass(frozen=True)
class HandoffPackage:
    run_id: str
    scholar: Scholar
    representatives: list[Paper]
    reading_queue: list[CitingPaper]
    pilot_queue: list[CitingPaper]
    review_template: list[ReviewWorksheet]
    chronology_reviews: list[dict[str, Any]] | None
    metadata_supplements: dict[str, Any] | None = None


def _load(path: Path, payload_type):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        envelope = Envelope[payload_type].model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ConsumerError(f"Cannot read valid JSON from {path.name}") from None
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        location = ".".join(str(part) for part in first["loc"])
        raise ConsumerError(f"Invalid {path.name} at {location}: {first['msg']}") from None
    if raw["run_id"] != envelope.run_id:
        raise ConsumerError(f"{path.name} run_id must not require normalization")
    return raw, envelope


def _key(row) -> tuple[str, str]:
    return row.target_paper_id, row.citing_id


def _read_metadata_supplements(directory: Path, run_id: str, reading: list[CitingPaper]) -> dict[str, Any] | None:
    try:
        result = _read_supplement_envelope(directory, run_id, [row.model_dump(mode="json") for row in reading])
    except HandoffError as error:
        raise ConsumerError(str(error)) from None
    return result[0]["data"] if result is not None else None


def _check_return_identity(rows: list[ReviewWorksheet], package: HandoffPackage) -> None:
    original = {_key(row): row for row in package.reading_queue}
    template = {_key(row): row for row in package.review_template}
    seen, evidence_ids = set(), set()
    for row in rows:
        key = _key(row)
        if row.source_run_id != package.run_id:
            raise ConsumerError("Review source_run_id does not match the handoff run")
        if key in seen:
            raise ConsumerError("Duplicate (target_paper_id, citing_id) in returned worksheet")
        seen.add(key)
        if key not in original:
            raise ConsumerError("Returned relation is outside this handoff queue")
        if row.paper_id != original[key].paper_id:
            raise ConsumerError("Worksheet paper_id must retain A's original citing-paper ID, not the target ID")
        if row.chronology_check_required != template[key].chronology_check_required:
            raise ConsumerError("Preserve A's chronology_check_required; record the outcome in chronology_status/evidence")
        if row.evidence_id is not None:
            if row.evidence_id in evidence_ids:
                raise ConsumerError("Non-null evidence_id values must be unique within the return")
            evidence_ids.add(row.evidence_id)


def read_handoff(handoff_dir: Path) -> HandoffPackage:
    """Validate the current frozen 30-relation / 29-citing-ID handoff locally."""
    handoff_dir = Path(handoff_dir)
    schemas = {"scholar": Scholar, "representative_papers": list[Paper], "reading_queue": list[CitingPaper],
               "pilot_queue": list[CitingPaper], "review_template": list[ReviewWorksheet]}
    loaded = {name: _load(handoff_dir / f"{name}.json", model) for name, model in schemas.items()}
    run_ids = {envelope.run_id for _, envelope in loaded.values()}
    if len(run_ids) != 1:
        raise ConsumerError("All handoff envelopes must share one run_id")
    run_id = next(iter(run_ids))
    representatives = loaded["representative_papers"][1].data
    targets = {row.paper_id: row for row in representatives}
    if len(representatives) != 4 or len(targets) != 4:
        raise ConsumerError("Handoff requires four unique target paper IDs")
    doi_targets = {row.external_ids.get("doi", ""): row.paper_id for row in representatives}
    if set(doi_targets) != set(_AGREED_ALLOCATIONS):
        raise ConsumerError("Representative DOIs must match the four agreed targets")
    reading = loaded["reading_queue"][1].data
    if len(reading) != 30 or len({_key(row) for row in reading}) != 30:
        raise ConsumerError("Reading queue must contain 30 distinct target/citing relations")
    if len({row.citing_id for row in reading}) != 29:
        raise ConsumerError("This frozen handoff requires 29 distinct citing IDs across 30 relations")
    counts = Counter(row.target_paper_id for row in reading)
    if counts != Counter({doi_targets[doi]: limit for doi, limit in _AGREED_ALLOCATIONS.items()}):
        raise ConsumerError("Reading relations must retain the agreed 10/10/5/5 target allocation")
    if any(not row.candidate_selected or not row.selected_for_deep_read or row.relation_status != "database_confirmed" for row in reading):
        raise ConsumerError("Reading queue must retain selected, database-confirmed source relations")
    # Existing A models normalize strings. Reject any identifier alteration.
    for name, id_fields in (("representative_papers", ("paper_id",)),
                            ("reading_queue", ("paper_id", "citing_id", "target_paper_id")),
                            ("pilot_queue", ("paper_id", "citing_id", "target_paper_id"))):
        raw, envelope = loaded[name]
        for record, row in zip(raw["data"], envelope.data):
            if any(record[field] != getattr(row, field) for field in id_fields):
                raise ConsumerError(f"{name} IDs must retain their exact original values")
    pilot = loaded["pilot_queue"][1].data
    expected_pilot = [row for row in reading if row.target_paper_id == doi_targets[_LGESQL_DOI]][:5]
    if len(pilot) != 5 or [row.model_dump() for row in pilot] != [row.model_dump() for row in expected_pilot]:
        raise ConsumerError("Pilot must preserve the first five LGESQL reading rows, including IDs, order and metadata")
    chronology = None
    if (handoff_dir / "chronology_reviews.json").exists():
        _, extra = _load(handoff_dir / "chronology_reviews.json", list[dict[str, Any]])
        if extra.run_id != run_id:
            raise ConsumerError("chronology_reviews must belong to the same handoff run")
        chronology = extra.data
    package = HandoffPackage(run_id, loaded["scholar"][1].data, representatives, reading, pilot,
                             loaded["review_template"][1].data, chronology,
                             _read_metadata_supplements(handoff_dir, run_id, reading))
    if len(package.review_template) != 30 or {_key(row) for row in package.review_template} != {_key(row) for row in reading}:
        raise ConsumerError("Review template must cover exactly the 30 handoff relations")
    _check_return_identity(package.review_template, package)
    if any(row.status != "not_started" for row in package.review_template):
        raise ConsumerError("Frozen review_template must remain unstarted; return work in a separate file")
    return package


def paper_locator(package: HandoffPackage, target_paper_id: str, citing_id: str) -> dict[str, Any]:
    """Return actionable DOI metadata while retaining the original relation IDs.

    A corrected locator never changes the frozen Paper or implies that its
    citation edge, quoted text or citation intent has been verified.
    """
    key = target_paper_id, citing_id
    row = next((item for item in package.reading_queue if _key(item) == key), None)
    if row is None:
        raise ConsumerError("Cannot locate a relation outside this handoff queue")
    correction = next((item for item in (package.metadata_supplements or {}).get("identifier_corrections", [])
                       if (item["target_paper_id"], item["citing_id"]) == key), None)
    original_doi = (_doi_identifier(row.external_ids.get("doi")) or _doi_identifier(row.paper_id)
                    or _doi_identifier(row.citing_id))
    corrected_doi = _doi_identifier(correction["corrected_doi"]) if correction else None
    locator_doi = corrected_doi or original_doi
    return {
        "target_paper_id": row.target_paper_id, "citing_id": row.citing_id, "paper_id": row.paper_id,
        "title": row.title, "original_doi": correction["original_doi"] if correction else original_doi,
        "corrected_doi": corrected_doi, "locator_doi": locator_doi,
        "locator_url": f"https://doi.org/{quote(locator_doi, safe='/')}" if locator_doi else None,
        "locator_doi_source": "metadata_supplement" if correction else "source_record" if original_doi else "unknown",
        "locator_source_urls": list(correction["source_urls"]) if correction else list(dict.fromkeys(source.url for source in row.sources)),
        "identifier_correction_available": correction is not None,
        "limitation": "Identifier metadata for locating this same paper; not citation-edge or semantic verification. Historical IDs remain unchanged.",
    }


def handoff_summary(package: HandoffPackage) -> dict[str, Any]:
    """Expose five pilot titles/links without loading PDFs or inferring intent."""
    supplements = package.metadata_supplements or {}
    abstracts = {(item["target_paper_id"], item["citing_id"]): item for item in supplements.get("abstract_supplements", [])}
    corrections = {(item["target_paper_id"], item["citing_id"]): item for item in supplements.get("identifier_corrections", [])}
    return {
        "run_id": package.run_id, "reading_relations": len(package.reading_queue),
        "unique_citing_ids": len({row.citing_id for row in package.reading_queue}),
        "pilot_relations": len(package.pilot_queue),
        "pilot": [{**paper_locator(package, row.target_paper_id, row.citing_id),
                   "source_urls": list(dict.fromkeys(source.url for source in row.sources)),
                   "full_text_candidates": row.full_text_candidates, "abstract_available": bool(row.abstract and row.abstract.strip()),
                   "metadata_supplement_available": _key(row) in abstracts or _key(row) in corrections,
                   "abstract_supplement_available": _nonblank(abstracts.get(_key(row), {}).get("abstract")),
                   "identifier_correction_available": _key(row) in corrections}
                  for row in package.pilot_queue],
        "identifier_corrections": [paper_locator(package, target, citing) for target, citing in corrections],
        "metadata_supplements": {"present": package.metadata_supplements is not None,
                                 "source_audit_run_id": supplements.get("source_audit_run_id"),
                                 "abstract_records": len(abstracts),
                                 "abstracts_available": sum(_nonblank(item.get("abstract")) for item in abstracts.values()),
                                 "identifier_correction_records": len(corrections), "base_records_modified": False},
        "limitation": "Metadata and structural checks only. Links are not fetched; 29 IDs do not mean 29 independent teams.",
    }


def validate_review_results(handoff: Path | HandoffPackage, results_path: Path) -> dict[str, Any]:
    """Validate a partial or full worksheet return, without a completion claim."""
    package = read_handoff(handoff) if not isinstance(handoff, HandoffPackage) else handoff
    _, results = _load(Path(results_path), list[ReviewWorksheet])
    if results.run_id != package.run_id:
        raise ConsumerError("Returned envelope run_id does not match the handoff run")
    _check_return_identity(results.data, package)
    counts = Counter(row.check_status for row in results.data)
    returned_keys = {_key(row) for row in results.data}
    missing = [_key(row) for row in package.reading_queue if _key(row) not in returned_keys]
    return {
        "worksheet_valid": True, "run_id": package.run_id,
        "expected_relations": 30, "returned_relations": len(results.data), "omitted_relations": len(missing),
        "return_scope": "full_queue" if not missing else "partial_queue",
        "not_started_relations": sum(row.status == "not_started" for row in results.data),
        "without_check_status": counts[None],
        "check_status_counts": {status: counts[status] for status in _CHECK_STATUSES},
        "all_relations_marked_verified": not missing and counts["verified"] == 30,
        "missing_joint_keys": [{"target_paper_id": target, "citing_id": citing} for target, citing in missing],
        "formal_evidence_schema_validated": False,
        "mapping": "Formal evidence target paper_id comes from target_paper_id. Worksheet paper_id retains A's citing-paper ID.",
        "limitation": "Validates structure and declared state only, not quotation fidelity, semantic support, source accessibility or author honors.",
    }
