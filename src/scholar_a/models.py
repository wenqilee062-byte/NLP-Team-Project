"""Versioned, validated file contracts shared by the A/B/C modules."""

from typing import Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Reject unrecognised fields without treating absent metadata as false."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


DataT = TypeVar("DataT")


class Envelope(StrictModel, Generic[DataT]):
    """Wrap an output payload with its schema, run and timezone-aware timestamp."""

    schema_version: Literal["0.1"] = "0.1"
    run_id: str = Field(min_length=1)
    created_at: AwareDatetime
    data: DataT


class Author(StrictModel):
    name: str = Field(min_length=1)
    external_ids: dict[str, str] = Field(default_factory=dict)
    institutions: list[str] = Field(default_factory=list)


class Provenance(StrictModel):
    source: str = Field(min_length=1)
    url: str = Field(min_length=1)
    retrieved_at: AwareDatetime
    query: str | None = None
    relation: str | None = None


class Paper(StrictModel):
    paper_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    year: int | None = None
    publication_date: str | None = None
    publication_date_precision: str | None = None
    authors: list[Author] = Field(default_factory=list)
    venue: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    cited_by_count: int | None = Field(default=None, ge=0)
    abstract: str | None = None
    full_text_candidates: list[str] = Field(default_factory=list)
    sources: list[Provenance] = Field(default_factory=list)
    selection_reason: str | None = None
    contribution: str | None = None
    missing_metadata: dict[str, str] = Field(default_factory=dict)


class Scholar(StrictModel):
    author_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    institution: str = Field(min_length=1)
    homepage: str = Field(min_length=1)
    orcid: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    identity_sources: list[Provenance] = Field(default_factory=list)
    identity_status: Literal["verified", "needs_review"]
    identity_notes: list[str] = Field(default_factory=list)


class CitingPaper(Paper):
    citing_id: str = Field(min_length=1)
    target_paper_id: str = Field(min_length=1)
    relation_status: Literal["database_confirmed", "needs_verification"]
    chronological_order: Literal["earlier", "later", "same_or_later", "same_year_order_unknown", "unknown"] = "unknown"
    discovery_methods: list[str] = Field(default_factory=list)
    candidate_selected: bool = False
    selected_for_deep_read: bool = False
