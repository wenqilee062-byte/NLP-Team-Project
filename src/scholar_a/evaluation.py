"""Independent human-reference evaluation with no retrieval or automatic gold.

The frozen preparation file, human annotations and explicit predictions are
separate inputs. Pending labels yield readiness only, never quality metrics.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError, model_validator


Text = Annotated[StrictStr, Field(min_length=1, pattern=r"\S")]
Digest = Annotated[StrictStr, Field(pattern=r"^[a-f0-9]{64}$")]
Task = Literal["identity", "direct_relation", "deduplication", "date_order", "publication_scope"]
Split = Literal["development", "holdout"]
UNKNOWN = {"unknown", "insufficient_evidence", "insufficient_precision"}
ROOT = Path(__file__).resolve().parents[2]


class EvaluationError(ValueError):
    """Inputs lack a valid, independently supplied evaluation contract."""


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, revalidate_instances="always")


class IdentityLabels(ClosedModel):
    task: Literal["identity"]
    verdict: Literal["same_person", "mixed_or_different", "insufficient_evidence"]
    profile_completeness: Literal["complete", "partial", "unknown"]


class RelationLabels(ClosedModel):
    task: Literal["direct_relation"]
    verdict: Literal["direct_reference", "no_direct_reference", "insufficient_evidence"]


class DeduplicationLabels(ClosedModel):
    task: Literal["deduplication"]
    same_work_family: Literal["yes", "no", "unknown"]
    same_relation: Literal["yes", "no", "unknown"]


class DateLabels(ClosedModel):
    task: Literal["date_order"]
    order: Literal["later", "same_or_later", "earlier", "insufficient_precision"]
    version_pair: Literal["formal_publication", "preprint_v1", "specified_other", "unknown"]
    citing_version_id: Text | None
    target_version_id: Text | None
    version_note: Text
    citing_precision: Literal["day", "month", "year", "unknown"]
    target_precision: Literal["day", "month", "year", "unknown"]

    @model_validator(mode="after")
    def check_context(self):
        if self.version_pair == "unknown":
            if self.order != "insufficient_precision" or self.citing_precision != "unknown" or self.target_precision != "unknown" or self.citing_version_id is not None or self.target_version_id is not None:
                raise ValueError("Unknown version context must abstain on dates/precision and leave version IDs null")
        elif self.citing_version_id is None or self.target_version_id is None:
            raise ValueError("Known version context requires both explicit version IDs")
        return self


class ScopeLabels(ClosedModel):
    task: Literal["publication_scope"]
    scope: Literal["paper", "chapter", "book", "proceedings", "issue", "other", "insufficient_evidence"]


Labels = Annotated[IdentityLabels | RelationLabels | DeduplicationLabels | DateLabels | ScopeLabels, Field(discriminator="task")]
LABEL_FIELDS = {
    "identity": ("verdict", "profile_completeness"), "direct_relation": ("verdict",),
    "deduplication": ("same_work_family", "same_relation"),
    "date_order": ("order", "version_pair", "citing_precision", "target_precision"),
    "publication_scope": ("scope",),
}


class SourceLocator(ClosedModel):
    file: Text
    json_pointer: StrictStr


class ReferenceCase(ClosedModel):
    case_id: Text
    task: Task
    question: Text
    objects: list[dict[str, Any]] = Field(min_length=1)
    source_locators: list[SourceLocator] = Field(min_length=1)
    system_current: dict[str, Any]
    leakage_keys: list[Text] = Field(min_length=1)
    known_development_seed: StrictBool
    human_gold: dict[str, Any]
    split_group_id: Text
    proposed_split: Literal["development", "holdout_candidate"]


class ReferenceDocument(ClosedModel):
    schema_version: Literal["0.1"]
    artifact_type: Literal["member_a_reference_preparation"]
    reference_version: Text
    created_at: AwareDatetime
    source_run_id: Text
    input_sha256: dict[Text, Digest]
    human_reviewed: Literal[False]
    gold_status: Literal["all_pending"]
    split_status: Literal["proposed_not_locked"]
    holdout_tuning_prohibited_after_lock: StrictBool
    independent_test_set_claimed: Literal[False]
    source_metadata_already_seen: StrictBool
    target_papers_are_development_anchors: StrictBool
    sampling: Text
    label_guidance: dict[Task, Text]
    cases: list[ReferenceCase] = Field(min_length=1)
    summary: dict[str, Any]
    evaluation_policy: list[Text]


class Evidence(ClosedModel):
    source_type: Literal["primary_record", "primary_text", "access_attempt"]
    url: Text | None = None
    file: Text | None = None
    file_sha256: Digest | None = None
    json_pointer: StrictStr | None = None
    locator: Text
    observation: Text
    rationale: Text
    supports_fields: list[Text] = Field(min_length=1)
    accessed_at: AwareDatetime

    @model_validator(mode="after")
    def check_source(self):
        if not self.url and not self.file:
            raise ValueError("Evidence requires a public URL or a saved source file")
        if self.url:
            parsed = urlsplit(self.url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Evidence URL must be public HTTP(S) without embedded credentials")
        if self.file:
            if self.file_sha256 is None:
                raise ValueError("Saved evidence requires file_sha256")
            _safe_relative(self.file)
        elif self.file_sha256 is not None or self.json_pointer is not None:
            raise ValueError("File hashes and JSON Pointers require a saved source file")
        if self.json_pointer is not None and re.search(r"~(?![01])", self.json_pointer):
            raise ValueError("Invalid JSON Pointer")
        if self.json_pointer and not self.json_pointer.startswith("/"):
            raise ValueError("JSON Pointer must be empty or start with slash")
        if len(self.supports_fields) != len(set(self.supports_fields)):
            raise ValueError("Evidence supports_fields must be unique")
        return self


class HumanAnnotation(ClosedModel):
    case_id: Text
    task: Task
    question: Text
    objects: list[dict[str, Any]] = Field(min_length=1)
    status: Literal["pending", "in_progress", "completed"] = "pending"
    human_reviewed: StrictBool = False
    reviewer: Text | None = None
    reviewed_at: AwareDatetime | None = None
    labels: Labels | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    notes: Text | None = None

    @model_validator(mode="after")
    def check_review(self):
        if self.labels is not None and self.labels.task != self.task:
            raise ValueError("Human label task does not match the case")
        if self.status == "completed":
            if not self.human_reviewed or self.reviewer is None or self.reviewed_at is None or self.labels is None or not self.evidence:
                raise ValueError("Completed human annotations require reviewer, time, labels and evidence")
            values = label_values(self.labels)
            for field, value in values.items():
                supporting = [item for item in self.evidence if field in item.supports_fields]
                if not supporting:
                    raise ValueError(f"Human label {field} lacks supporting evidence")
                if value not in UNKNOWN and not any(item.source_type in {"primary_record", "primary_text"} for item in supporting):
                    raise ValueError(f"Known human label {field} requires a primary source, not only access attempts")
            if any(item.accessed_at > self.reviewed_at for item in self.evidence):
                raise ValueError("Source access cannot follow the human review timestamp")
        elif self.human_reviewed:
            raise ValueError("Only completed reviews can set human_reviewed=true")
        if self.status == "pending" and (self.labels is not None or self.reviewer is not None or self.reviewed_at is not None or self.evidence):
            raise ValueError("Pending entries must remain unlabelled; use in_progress for actual partial work")
        if any(set(item.supports_fields) - set(LABEL_FIELDS[self.task]) for item in self.evidence):
            raise ValueError("Evidence names an unknown label subfield")
        return self


class SplitLock(ClosedModel):
    status: Literal["proposed", "locked"] = "proposed"
    assignments: dict[Text, Split]
    locked_by: Text | None = None
    locked_at: AwareDatetime | None = None
    no_holdout_tuning: StrictBool = False
    notes: Text | None = None

    @model_validator(mode="after")
    def check_lock(self):
        if self.status == "locked" and (self.locked_by is None or self.locked_at is None or not self.no_holdout_tuning):
            raise ValueError("Locked splits require an owner, timestamp and no-holdout-tuning commitment")
        if self.status == "proposed" and (self.locked_by is not None or self.locked_at is not None):
            raise ValueError("Proposed splits cannot carry a completed lock")
        return self


class AnnotationDocument(ClosedModel):
    schema_version: Literal["0.1"] = "0.1"
    artifact_type: Literal["member_a_human_annotations"] = "member_a_human_annotations"
    reference_sha256: Digest
    reference_version: Text
    source_run_id: Text
    created_at: AwareDatetime
    split_lock: SplitLock
    cases: list[HumanAnnotation] = Field(min_length=1)


class SplitDocument(ClosedModel):
    schema_version: Literal["0.1"] = "0.1"
    artifact_type: Literal["member_a_evaluation_split_lock"] = "member_a_evaluation_split_lock"
    reference_sha256: Digest
    reference_version: Text
    source_run_id: Text
    created_at: AwareDatetime
    split_lock: SplitLock


class MappingTrace(ClosedModel):
    field: Text
    rule_id: Text
    source_fields: list[Text]
    source_values: dict[str, Any]
    rationale: Text


class Prediction(ClosedModel):
    case_id: Text
    task: Task
    status: Literal["pending", "produced"] = "pending"
    labels: Labels | None = None
    generated_at: AwareDatetime | None = None
    notes: Text | None = None
    mapping_trace: list[MappingTrace] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_prediction(self):
        if self.labels is not None and self.labels.task != self.task:
            raise ValueError("Prediction label task does not match the case")
        if self.status == "produced" and (self.labels is None or self.generated_at is None):
            raise ValueError("Produced predictions require explicit labels and generation time")
        if self.status == "pending" and (self.labels is not None or self.generated_at is not None):
            raise ValueError("Pending predictions must remain empty")
        return self


class Producer(ClosedModel):
    name: Text | None = None
    version: Text | None = None
    method: Literal["rules", "model", "manual_predictions", "synthetic_test"] | None = None
    description: Text | None = None
    human_gold_used_as_input: StrictBool = False
    holdout_labels_used_for_tuning: StrictBool = False


class PredictionDocument(ClosedModel):
    schema_version: Literal["0.1"] = "0.1"
    artifact_type: Literal["member_a_predictions"] = "member_a_predictions"
    reference_sha256: Digest
    reference_version: Text
    source_run_id: Text
    created_at: AwareDatetime
    split_lock_sha256: Digest | None = None
    producer: Producer
    cases: list[Prediction] = Field(min_length=1)


def label_values(labels: BaseModel) -> dict[str, str]:
    return {field: getattr(labels, field) for field in LABEL_FIELDS[labels.task]}


def _safe_relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or path.drive or any(part in {"..", "."} or part.startswith(".") for part in path.parts):
        raise EvaluationError("Saved evidence must use a non-hidden repository-relative path without traversal")
    return path


def _validate_file_evidence(item: Evidence, root: Path) -> None:
    if item.file is None:
        return
    path = (root / _safe_relative(item.file)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise EvaluationError("Evidence resolves outside the repository")
    try:
        content = path.read_bytes()
    except OSError:
        raise EvaluationError("Saved evidence file is unavailable") from None
    if hashlib.sha256(content).hexdigest() != item.file_sha256:
        raise EvaluationError("Saved evidence hash does not match")
    if item.source_type != "access_attempt" and path.suffix.casefold() == ".json":
        try:
            document = json.loads(content)
        except ValueError:
            raise EvaluationError("Saved JSON evidence cannot be parsed") from None
        derived_types = {"member_a_reference_preparation", "member_a_human_annotations", "member_a_predictions",
                         "member_a_evaluation_results", "member_a_evaluation_readiness", "candidate_quality_audit"}
        if isinstance(document, dict) and document.get("artifact_type") in derived_types:
            raise EvaluationError("System preparation, predictions and audit artifacts are not primary human evidence")
        if path.name in {"scholar.json", "citing_papers.json", "representative_papers.json", "quality.json", "coverage.json", "publication_checks.json"}:
            raise EvaluationError("Normalized system outputs are not primary human evidence; cite saved source responses or original text")
    if item.json_pointer is not None:
        try:
            value = json.loads(content)
            for token in item.json_pointer.split("/")[1:]:
                token = token.replace("~1", "/").replace("~0", "~")
                if isinstance(value, list) and not re.fullmatch(r"0|[1-9][0-9]*", token):
                    raise ValueError("Invalid array index")
                value = value[int(token)] if isinstance(value, list) else value[token]
        except (ValueError, KeyError, TypeError, IndexError):
            raise EvaluationError("Saved evidence JSON Pointer cannot be resolved") from None


def load_reference(path: Path) -> tuple[ReferenceDocument, str]:
    content = Path(path).read_bytes()
    document = ReferenceDocument.model_validate_json(content)
    if len({case.case_id for case in document.cases}) != len(document.cases):
        raise EvaluationError("Frozen reference case IDs must be unique")
    if any(case.human_gold.get("status") != "pending" or case.human_gold.get("human_reviewed") is not False or case.human_gold.get("labels") is not None for case in document.cases):
        raise EvaluationError("Use the unchanged preparation reference; human labels belong in a separate annotations file")
    return document, hashlib.sha256(content).hexdigest()


def make_templates(reference: ReferenceDocument, digest: str) -> tuple[AnnotationDocument, PredictionDocument]:
    """Copy questions/objects, never system_current, into wholly pending templates."""
    common = {"reference_sha256": digest, "reference_version": reference.reference_version,
              "source_run_id": reference.source_run_id, "created_at": datetime.now(UTC)}
    annotations = AnnotationDocument(**common,
        split_lock=SplitLock(assignments={case.case_id: "development" if case.proposed_split == "development" else "holdout" for case in reference.cases}),
        cases=[HumanAnnotation(case_id=case.case_id, task=case.task, question=case.question, objects=case.objects) for case in reference.cases])
    predictions = PredictionDocument(**common, producer=Producer(),
        cases=[Prediction(case_id=case.case_id, task=case.task) for case in reference.cases])
    return annotations, predictions


def _case_map(cases: list, expected: dict, name: str) -> dict:
    values = {case.case_id: case for case in cases}
    if len(values) != len(cases) or set(values) != set(expected):
        raise EvaluationError(f"{name} must contain every frozen case exactly once; subsets cannot change the denominator")
    if any(values[key].task != expected[key].task for key in expected):
        raise EvaluationError(f"{name} task disagrees with the frozen reference")
    return values


def split_fingerprint(lock: SplitLock) -> str:
    """Bind predictions to the exact canonical assignments and lock declaration."""
    return hashlib.sha256(json.dumps(lock.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_split_lock(reference: ReferenceDocument, lock: SplitLock) -> None:
    """Check splitting using only reference objects and the separate split lock."""
    expected = {case.case_id: case for case in reference.cases}
    assignments = lock.assignments
    if set(assignments) != set(expected):
        raise EvaluationError("Split assignments must cover every case exactly once")
    seen_groups = {}
    for case in reference.cases:
        split = assignments[case.case_id]
        if case.known_development_seed and split != "development":
            raise EvaluationError("Known development seeds cannot be assigned to holdout")
        keys = {"group:" + case.split_group_id, *("leakage:" + value for value in case.leakage_keys)}
        for obj in case.objects:
            keys.update("work:" + str(obj[field]) for field in ("citing_id", "paper_id") if obj.get(field))
            if obj.get("author_id"):
                keys.add("author:" + str(obj["author_id"]))
        for key in keys:
            if key in seen_groups and seen_groups[key] != split:
                raise EvaluationError("Shared reference groups, versions or citing objects cross development/holdout splits")
            seen_groups[key] = split


def predict_baseline(reference: ReferenceDocument, digest: str, splits: SplitDocument) -> PredictionDocument:
    """Map frozen machine fields conservatively; never load human annotations.

    Global identity_status does not establish any of the three scoped identity
    questions. Date values alone do not establish a comparable version pair.
    """
    splits = SplitDocument.model_validate(splits)
    if (splits.reference_sha256, splits.reference_version, splits.source_run_id) != (digest, reference.reference_version, reference.source_run_id):
        raise EvaluationError("Split file does not bind to the exact frozen reference")
    if splits.split_lock.status != "locked":
        raise EvaluationError("Split lock is not finalized; baseline predictions were not generated")
    validate_split_lock(reference, splits.split_lock)
    timestamp = datetime.now(UTC)
    if splits.split_lock.locked_at > timestamp:
        raise EvaluationError("Split lock timestamp is in the future")
    results = []
    scope_map = {"article": "paper", "journal-article": "paper", "conference-paper": "paper",
                 "proceedings-article": "paper", "preprint": "paper", "review": "paper",
                 "book": "book", "edited-book": "book", "monograph": "book", "reference-book": "book",
                 "book-chapter": "chapter", "chapter": "chapter", "proceedings": "proceedings",
                 "proceedings-series": "proceedings", "journal-issue": "issue", "journal-volume": "issue"}
    for case in reference.cases:
        current, values, trace = case.system_current, {"task": case.task}, []
        def emit(field, value, rule, keys, reason):
            values[field] = value
            trace.append(MappingTrace(field=field, rule_id=rule,
                         source_fields=["system_current." + key for key in keys],
                         source_values={key: current.get(key) for key in keys}, rationale=reason))
        if case.task == "identity":
            family = case.objects[0].get("identifier_family", "unspecified")
            scoped_field = f"{family}_identity_status"
            scoped = current.get(scoped_field)
            verdict = scoped if scoped in {"same_person", "mixed_or_different"} else "insufficient_evidence"
            emit("verdict", verdict, "identity.scoped_status_only", [scoped_field, "identity_status"],
                 f"Only a machine field specific to {family} is usable; global verified status and prose identity_notes are not interpreted.")
            completeness = current.get("profile_completeness")
            emit("profile_completeness", completeness if completeness in {"complete", "partial"} else "unknown",
                 "identity.explicit_completeness_only", ["profile_completeness"], "Identity verification does not establish profile completeness.")
        elif case.task == "direct_relation":
            emit("verdict", "direct_reference" if current.get("relation_status") == "database_confirmed" else "insufficient_evidence",
                 "relation.database_metadata_baseline", ["relation_status"],
                 "A database-confirmed edge becomes a baseline prediction only, never human gold or citation intent; unverified/absent edges are unknown, not negative.")
        elif case.task == "deduplication":
            aliases = current.get("saved_version_aliases")
            alias_pair = isinstance(aliases, list) and any(str(v).startswith("doi:") for v in aliases) and any(str(v).startswith("arxiv:") for v in aliases)
            linked = bool(current.get("explicit_shared_id_group")) or alias_pair
            same_work = "yes" if linked and current.get("multiple_publisher_dois") is not True else "unknown"
            emit("same_work_family", same_work, "dedup.explicit_upstream_id_link",
                 ["explicit_shared_id_group", "saved_version_aliases", "multiple_publisher_dois"],
                 "Predict from the saved explicit ID linkage; conflicting publisher IDs abstain. No title matching or human version confirmation is inferred.")
            relation_keys = {(obj.get("target_paper_id"), obj.get("citing_id")) for obj in case.objects}
            same_relation = "no" if current.get("cross_target") is True else (
                "yes" if len(case.objects) >= 2 and len(relation_keys) == 1 and None not in next(iter(relation_keys)) else "unknown")
            emit("same_relation", same_relation, "dedup.relation_keys_separate", ["cross_target", "different_citing_ids"],
                 "Different targets are different relations even for one work; a single saved alias list does not prove a relation pair identical.")
        elif case.task == "date_order":
            citing = current.get("citing") if isinstance(current.get("citing"), dict) else {}
            target = current.get("target") if isinstance(current.get("target"), dict) else {}
            pair = current.get("version_pair")
            citing_id, target_id = current.get("citing_version_id"), current.get("target_version_id")
            cp, tp = citing.get("precision"), target.get("publication_date_precision")
            explicit = pair in {"formal_publication", "preprint_v1", "specified_other"} and isinstance(citing_id, str) and bool(citing_id.strip()) and isinstance(target_id, str) and bool(target_id.strip()) and cp in {"day", "month", "year"} and tp in {"day", "month", "year"}
            order = citing.get("chronological_order")
            date_values = {"order": order if explicit and order in {"later", "same_or_later", "earlier"} else "insufficient_precision",
                           "version_pair": pair if explicit else "unknown", "citing_version_id": citing_id if explicit else None,
                           "target_version_id": target_id if explicit else None, "citing_precision": cp if explicit else "unknown",
                           "target_precision": tp if explicit else "unknown",
                           "version_note": "Used explicit machine version-pair identifiers and date precision." if explicit else "No explicit comparable machine version pair with both date precisions; do not infer formal publication or arXiv v1 from a date/DOI alone."}
            for field, value in date_values.items():
                emit(field, value, "date.explicit_version_context_or_abstain",
                     ["version_pair", "citing_version_id", "target_version_id", "citing", "target"], date_values["version_note"])
        else:
            types = current.get("source_work_types")
            types = types if isinstance(types, list) and all(isinstance(value, str) for value in types) else []
            mapped = {scope_map[value.casefold()] for value in types if value.casefold() in scope_map}
            verdict = next(iter(mapped)) if len(mapped) == 1 and all(value.casefold() in scope_map for value in types) else "insufficient_evidence"
            emit("scope", verdict, "scope.unanimous_structured_types", ["source_work_types"],
                 "Use an unambiguous structured type mapping only; conflicting/unsupported types abstain. Ignore title heuristics and sidecar corrections as labels.")
        results.append(Prediction(case_id=case.case_id, task=case.task, status="produced", labels=values,
                                  generated_at=timestamp, mapping_trace=trace,
                                  notes="Conservative machine-field baseline prediction, not a human label or a quality claim."))
    return PredictionDocument(reference_sha256=digest, reference_version=reference.reference_version,
        source_run_id=reference.source_run_id, created_at=timestamp, split_lock_sha256=split_fingerprint(splits.split_lock),
        producer=Producer(name="member-a-structured-baseline", version="0.1", method="rules",
            description="Frozen system_current machine-field mapping; scoped identity, explicit version context, ambiguous-type abstention; no annotation file or human labels read."), cases=results)


def validate_inputs(reference: ReferenceDocument, digest: str, annotations: AnnotationDocument,
                    predictions: PredictionDocument | None = None, *, root: Path = ROOT) -> tuple[dict, dict]:
    """Check exact binding, evidence, timestamps and shared-object split leakage."""
    reference = ReferenceDocument.model_validate(reference)
    annotations = AnnotationDocument.model_validate(annotations)
    predictions = PredictionDocument.model_validate(predictions) if predictions is not None else None
    for filename, expected_hash in reference.input_sha256.items():
        path = (root / _safe_relative(filename)).resolve()
        if not path.is_relative_to(root.resolve()):
            raise EvaluationError("Reference input resolves outside the repository")
        try:
            actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            raise EvaluationError("A frozen reference source input is unavailable") from None
        if actual_hash != expected_hash:
            raise EvaluationError("A frozen reference source input hash has changed")
    expected = {case.case_id: case for case in reference.cases}
    for name, document in (("Annotations", annotations), ("Predictions", predictions)):
        if document is not None and (document.reference_sha256 != digest or document.reference_version != reference.reference_version or document.source_run_id != reference.source_run_id):
            raise EvaluationError(f"{name} do not bind to the exact frozen reference and source run")
    human = _case_map(annotations.cases, expected, "Annotations")
    predicted = _case_map(predictions.cases, expected, "Predictions") if predictions else {}
    assignments = annotations.split_lock.assignments
    validate_split_lock(reference, annotations.split_lock)
    for case in reference.cases:
        actual = human[case.case_id]
        if actual.question != case.question or actual.objects != case.objects:
            raise EvaluationError("Annotation questions/objects must remain identical to the frozen reference")
        split = assignments[case.case_id]
        for evidence in actual.evidence:
            _validate_file_evidence(evidence, root)
        locked_at = annotations.split_lock.locked_at
        if locked_at and actual.status == "completed" and actual.reviewed_at < locked_at:
            raise EvaluationError("Human labeling predates the split lock; an independent holdout cannot be retrofitted")
        prediction = predicted.get(case.case_id)
        if prediction and prediction.status == "produced" and locked_at:
            if prediction.generated_at < locked_at:
                raise EvaluationError("Prediction generation predates the declared split lock")
            if split == "holdout" and actual.status == "completed" and prediction.generated_at >= actual.reviewed_at:
                raise EvaluationError("Holdout predictions must be frozen before human gold is completed")
    if predictions:
        producer = predictions.producer
        if producer.human_gold_used_as_input or producer.holdout_labels_used_for_tuning:
            raise EvaluationError("Predictions using human gold or tuning on holdout labels cannot be evaluated as independent predictions")
        if any(case.status == "produced" for case in predictions.cases) and any(getattr(producer, field) is None for field in ("name", "version", "method", "description")):
            raise EvaluationError("Explicit predictions require a named/versioned producer and method description")
        if any(case.status == "produced" for case in predictions.cases) and predictions.split_lock_sha256 != split_fingerprint(annotations.split_lock):
            raise EvaluationError("Predictions do not bind to the exact locked assignments and declaration")
    return human, predicted


def readiness(reference: ReferenceDocument, digest: str, annotations: AnnotationDocument,
              predictions: PredictionDocument | None = None, *, root: Path = ROOT) -> dict:
    human, predicted = validate_inputs(reference, digest, annotations, predictions, root=root)
    completed = sum(case.status == "completed" for case in human.values())
    produced = sum(case.status == "produced" for case in predicted.values())
    reasons = []
    if annotations.split_lock.status != "locked":
        reasons.append("split_not_locked")
    if completed != len(reference.cases):
        reasons.append("human_annotations_pending")
    if produced != len(reference.cases):
        reasons.append("explicit_predictions_pending")
    return {"schema_version": "0.1", "artifact_type": "member_a_evaluation_readiness",
            "reference_sha256": digest, "source_run_id": reference.source_run_id,
            "created_at": datetime.now(UTC).isoformat(), "ready": not reasons, "blockers": reasons,
            "counts": {"reference_cases": len(reference.cases), "human_completed": completed,
                       "human_pending": len(reference.cases) - completed, "predictions_produced": produced,
                       "predictions_pending": len(reference.cases) - produced},
            "split_counts": dict(Counter(annotations.split_lock.assignments.values())),
            "quality_metrics_computed": False,
            "limitations": ["Readiness counts are workflow state, not accuracy, precision, recall or ranking quality.",
                            "Structural checks cannot prove the truth of human judgments or verify remote URL contents; primary-source review remains a human responsibility."]}


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def score(reference: ReferenceDocument, digest: str, annotations: AnnotationDocument,
          predictions: PredictionDocument, *, root: Path = ROOT) -> dict:
    """Score five tasks/subfields only after complete independent human review.

    Unknown human labels are excluded from quality denominators, while model
    abstentions on known gold count against accuracy and reduce coverage.
    """
    state = readiness(reference, digest, annotations, predictions, root=root)
    if not state["ready"]:
        raise EvaluationError("Evaluation refused: " + ", ".join(state["blockers"]))
    human = {case.case_id: case for case in annotations.cases}
    predicted = {case.case_id: case for case in predictions.cases}
    buckets = defaultdict(list)
    errors = []
    for case in reference.cases:
        gold, prediction = label_values(human[case.case_id].labels), label_values(predicted[case.case_id].labels)
        split = annotations.split_lock.assignments[case.case_id]
        context_mismatch = case.task == "date_order" and any(
            getattr(human[case.case_id].labels, field) != getattr(predicted[case.case_id].labels, field)
            for field in ("version_pair", "citing_version_id", "target_version_id"))
        for field in LABEL_FIELDS[case.task]:
            true, answer = gold[field], prediction[field]
            context_error = context_mismatch and field != "version_pair"
            buckets[(split, case.task, field)].append((true, answer, context_error))
            kind = ("prediction_on_unknown_gold" if true in UNKNOWN and answer not in UNKNOWN else
                    "version_context_mismatch" if true not in UNKNOWN and context_error else
                    "prediction_abstention" if true not in UNKNOWN and answer in UNKNOWN else
                    "label_mismatch" if true not in UNKNOWN and answer != true else None)
            if kind:
                errors.append({"case_id": case.case_id, "task": case.task, "split": split,
                               "split_group_id": case.split_group_id, "field": field,
                               "human_label": true, "prediction": answer, "kind": kind,
                               "human_evidence": [item.model_dump(mode="json") for item in human[case.case_id].evidence if field in item.supports_fields],
                               "interpretation": "Unknown human gold does not establish a false positive; inspect the source and version context." if true in UNKNOWN else "Review the cited human evidence and the independent prediction."})
    by_split = {}
    for split in ("development", "holdout"):
        tasks = {}
        for task, fields in LABEL_FIELDS.items():
            metrics = {}
            for field in fields:
                rows = buckets[(split, task, field)]
                known = [(gold, prediction, context) for gold, prediction, context in rows if gold not in UNKNOWN]
                answered = [(gold, prediction, context) for gold, prediction, context in known if prediction not in UNKNOWN]
                correct = sum(gold == prediction and not context for gold, prediction, context in known)
                confusion = defaultdict(Counter)
                for gold, prediction, context in known:
                    confusion[gold]["version_context_mismatch" if context else prediction] += 1
                metrics[field] = {
                    "total_cases": len(rows), "human_known": len(known), "human_unknown": len(rows) - len(known),
                    "prediction_unknown": sum(prediction in UNKNOWN for _, prediction, _ in rows),
                    "answered_on_known_gold": len(answered), "correct_on_known_gold": correct,
                    "accuracy_on_known_gold": _ratio(correct, len(known)),
                    "selective_accuracy": _ratio(correct, len(answered)),
                    "prediction_coverage_on_known_gold": _ratio(len(answered), len(known)),
                    "human_unknown_rate": _ratio(len(rows) - len(known), len(rows)),
                    "prediction_unknown_rate": _ratio(sum(prediction in UNKNOWN for _, prediction, _ in rows), len(rows)),
                    "predictions_on_unknown_gold": sum(gold in UNKNOWN and prediction not in UNKNOWN for gold, prediction, _ in rows),
                    "confusion_on_known_gold": {gold: dict(counts) for gold, counts in sorted(confusion.items())},
                }
            tasks[task] = metrics
        by_split[split] = {"case_count": sum(value == split for value in annotations.split_lock.assignments.values()), "tasks": tasks}
    return {"schema_version": "0.1", "artifact_type": "member_a_evaluation_results", "created_at": datetime.now(UTC).isoformat(),
            "reference_sha256": digest, "source_run_id": reference.source_run_id,
            "annotations_sha256": hashlib.sha256(json.dumps(annotations.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "predictions_sha256": hashlib.sha256(json.dumps(predictions.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "input_hash_scope": "Reference hash covers original bytes; annotation/prediction hashes cover sorted canonical validated JSON.",
            "prediction_producer": predictions.producer.model_dump(), "synthetic_test": predictions.producer.method == "synthetic_test",
            "quality_metrics_computed": True, "by_split": by_split, "errors": errors,
            "denominator_policy": {"accuracy_on_known_gold": "Correct predictions / human-known cases; prediction abstentions count as incorrect.",
                                   "selective_accuracy": "Correct predictions / answered human-known cases; always read alongside coverage.",
                                   "unknown_rates": "Unknown labels / all cases of this split/task/subfield; no unknown-as-negative conversion.",
                                   "empty_denominator": "null, never zero or perfect accuracy",
                                   "date_version_context": "If version_pair or either explicit version ID differs, date order/precision subfields are incorrect on known gold even when strings happen to match."},
            "limitations": ["Purposive sample of four known development targets; not population performance or a newly established blind test set.",
                            "No whole-web recall, ranking benefit or full-text citation-intent evaluation is claimed.",
                            "Development and holdout results remain separate; there is no pooled multi-task quality score.",
                            "Evidence and timing validation are structural; human review truth and undisclosed exposure cannot be mechanically proven."]}


def _write_new(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Create new pending annotation/prediction templates; never write labels")
    prepare.add_argument("--reference", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    baseline = commands.add_parser("predict-baseline", help="Read only the frozen reference and a separate locked split file; never human annotations")
    baseline.add_argument("--reference", type=Path, required=True)
    baseline.add_argument("--split-lock", dest="split_file", type=Path, required=True)
    baseline.add_argument("--output", type=Path, required=True)
    for command in ("check", "score"):
        sub = commands.add_parser(command, help="Readiness only" if command == "check" else "Refuse scoring until all evidence/labels/predictions and splits are valid")
        sub.add_argument("--reference", type=Path, required=True)
        sub.add_argument("--annotations", type=Path, required=True)
        sub.add_argument("--predictions", type=Path, required=command == "score")
        sub.add_argument("--output", type=Path)
        sub.add_argument("--source-root", type=Path, default=ROOT, help="Repository root for saved human evidence paths")
    args = parser.parse_args(argv)
    try:
        reference, digest = load_reference(args.reference)
        if args.command == "prepare":
            if args.output_dir.exists() or args.output_dir.is_symlink():
                raise EvaluationError("Template directory already exists; choose a new path")
            human, predictions = make_templates(reference, digest)
            args.output_dir.mkdir(parents=True, exist_ok=False)
            _write_new(args.output_dir / "annotations.json", human.model_dump(mode="json"))
            _write_new(args.output_dir / "predictions.json", predictions.model_dump(mode="json"))
            split_file = SplitDocument(reference_sha256=digest, reference_version=reference.reference_version,
                source_run_id=reference.source_run_id, created_at=human.created_at, split_lock=human.split_lock)
            _write_new(args.output_dir / "split-lock.json", split_file.model_dump(mode="json"))
            print(json.dumps({"status": "pending_templates_created", "cases": len(reference.cases), "human_labels_created": 0}))
            return 0
        if args.output and (args.output.exists() or args.output.is_symlink()):
            raise EvaluationError("Evaluation output already exists; choose a new path")
        if args.command == "predict-baseline":
            splits = SplitDocument.model_validate_json(args.split_file.read_bytes())
            predictions = predict_baseline(reference, digest, splits)
            _write_new(args.output, predictions.model_dump(mode="json"))
            print(json.dumps({"status": "baseline_predictions_created", "cases": len(predictions.cases),
                              "human_labels_read": False, "quality_metrics_computed": False}))
            return 0
        annotations = AnnotationDocument.model_validate_json(args.annotations.read_bytes())
        predictions = PredictionDocument.model_validate_json(args.predictions.read_bytes()) if args.predictions else None
        state = readiness(reference, digest, annotations, predictions, root=args.source_root)
        result = score(reference, digest, annotations, predictions, root=args.source_root) if args.command == "score" and state["ready"] else state
        if args.output:
            _write_new(args.output, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if args.command == "score" and not state["ready"] else 0
    except ValidationError as error:
        locations = [".".join(str(part) for part in item["loc"]) or "document" for item in error.errors(include_input=False)]
        print("evaluation schema error at: " + ", ".join(locations[:10]), file=sys.stderr)
        return 2
    except OSError as error:
        print(f"evaluation file error: {type(error).__name__}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"evaluation error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
