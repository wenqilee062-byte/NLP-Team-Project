"""Cross-check public identity metadata without asserting authenticated employment.

These helpers do not access the network or mutate their input records.  A positive
result links a public ORCID record to one publisher author entry; it does not
certify every work in an aggregation platform's author profile.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any


DEFAULT_NAME = "Lu Chen"
DEFAULT_ORCID = "0000-0001-8687-4806"
DEFAULT_INSTITUTION = "Shanghai Jiao Tong University"
DEFAULT_CROSSREF_DOI = "10.1145/3616855.3635753"


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", value).casefold()).strip()


def _orcid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(
        r"(?:https?://(?:www\.)?orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])",
        value.strip().strip("/"),
        flags=re.IGNORECASE,
    )
    return match.group(1).upper() if match else None


def _doi(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.IGNORECASE
    ).lower()
    return normalized if re.fullmatch(r"10\.\d{4,9}/\S+", normalized) else None


def extract_orcid_dois(record: Mapping[str, Any]) -> list[str]:
    """Return normalized, unique self DOI identifiers in public-record order.

    Accept a full ORCID ``/record`` response or a ``/works`` summary response.
    Missing/non-DOI IDs, malformed summaries, and DOI IDs explicitly marked as
    belonging to a containing work (``part-of``) are not paper identifiers.
    Titles, URLs and non-DOI identifiers are never guessed into DOIs.
    """
    raw = _mapping(record)
    works = _mapping(_mapping(raw.get("activities-summary")).get("works"))
    if "group" in raw:
        works = raw
    result: list[str] = []
    seen: set[str] = set()
    for group in _items(works.get("group")):
        for summary in _items(_mapping(group).get("work-summary")):
            ids = _mapping(_mapping(summary).get("external-ids"))
            for item in _items(ids.get("external-id")):
                external = _mapping(item)
                if _text(external.get("external-id-type")) != "doi":
                    continue
                relationship = external.get("external-id-relationship")
                if relationship is not None and _text(relationship) != "self":
                    continue
                value = _doi(external.get("external-id-value"))
                if value and value not in seen:
                    seen.add(value)
                    result.append(value)
    return result


def verify_identity(
    orcid_record: Mapping[str, Any],
    crossref_record: Mapping[str, Any],
    expected_name: str = DEFAULT_NAME,
    expected_orcid: str = DEFAULT_ORCID,
    institution: str = DEFAULT_INSTITUTION,
) -> tuple[bool, list[str]]:
    """Check a public ORCID record against one Crossref publisher author entry.

    ``orcid_record`` must be a full ORCID ``/record`` response.  Crossref may be
    its full ``/works/{doi}`` response or the contained ``message`` object.
    ``expected_name`` is the Romanized given-name then family-name form, not an
    unordered name-token set.  Names are matched conservatively after Unicode,
    case and punctuation normalization; reversed names are not interchangeable.

    Success requires the ORCID record's ID and structured name, a DOI shared by
    its works and Crossref, and a *single* Crossref author carrying the expected
    name, ORCID and institution affiliation.  The default source DOI to fetch is
    ``DEFAULT_CROSSREF_DOI``; another genuine shared DOI can also be checked.
    Notes always distinguish public publisher linkage from authenticated ORCID
    employment, including an empty employment list or an unauthenticated ORCID.
    """
    notes: list[str] = []
    record = _mapping(orcid_record)
    publisher = _mapping(crossref_record)
    if "message" in publisher:
        publisher = _mapping(publisher.get("message"))

    expected_id = _orcid(expected_orcid)
    expected_full_name = _text(expected_name)
    expected_affiliation = _text(institution)
    if not expected_id or not expected_full_name or not expected_affiliation:
        return False, ["Expected name, ORCID and institution must all be explicit and valid."]

    activity = _mapping(record.get("activities-summary"))
    employment_groups = _items(_mapping(activity.get("employments")).get("affiliation-group"))
    has_employment = any(
        _mapping(summary).get("employment-summary")
        for group in employment_groups
        for summary in _items(_mapping(group).get("summaries"))
    )
    if has_employment:
        notes.append("Public ORCID employment entries are present; this check does not authenticate employment.")
    else:
        notes.append("Public ORCID employments are empty or unavailable; no ORCID employment verification is claimed.")

    person_name = _mapping(_mapping(record.get("person")).get("name"))
    identifier = _mapping(record.get("orcid-identifier"))
    record_ids = [
        value for value in (
            identifier.get("path"), identifier.get("uri"),
            record.get("path"), person_name.get("path"),
        ) if value is not None
    ]
    if not record_ids or any(_orcid(value) != expected_id for value in record_ids):
        notes.append("ORCID record identifier is missing, inconsistent or different from the expected ORCID.")
        return False, notes

    given = _mapping(person_name.get("given-names")).get("value")
    family = _mapping(person_name.get("family-name")).get("value")
    if not _text(given) or not _text(family) or _text(f"{given} {family}") != expected_full_name:
        notes.append("ORCID structured given/family name does not match the expected name in that order.")
        return False, notes

    source_doi = _doi(publisher.get("DOI"))
    if not source_doi or source_doi not in extract_orcid_dois(record):
        notes.append("Crossref DOI is absent or not linked by a self DOI in the public ORCID works.")
        return False, notes

    matching_authors = []
    for item in _items(publisher.get("author")):
        author = _mapping(item)
        given = author.get("given")
        family = author.get("family")
        if not _text(given) or not _text(family):
            continue
        if _text(f"{given} {family}") != expected_full_name or _orcid(author.get("ORCID")) != expected_id:
            continue
        affiliations = _items(author.get("affiliation"))
        if any(
            f" {expected_affiliation} " in f" {_text(_mapping(affiliation).get('name'))} "
            for affiliation in affiliations
        ):
            matching_authors.append(author)

    if not matching_authors:
        notes.append("No single Crossref author links the expected name, ORCID and institution affiliation.")
        return False, notes

    for author in matching_authors:
        authenticated = author.get("authenticated-orcid")
        if authenticated is False:
            notes.append("Crossref authenticated-orcid=false; publisher-linked ORCID is not an authenticated ORCID assertion.")
        elif authenticated is True:
            notes.append("Crossref authenticated-orcid=true is a publisher flag, not independent verification of employment.")
        else:
            notes.append("Crossref authenticated-orcid is unknown; authentication is not assumed.")
    notes.append(
        f"Identity linked through one publisher author entry and shared DOI {source_doi}; "
        "this does not validate every work in an external author profile or prove current employment."
    )
    return True, list(dict.fromkeys(notes))
