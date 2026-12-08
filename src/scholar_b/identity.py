"""Citing-author identity and honor verification, kept separate from intent.

Name-based overlap and affiliation capture are conservative: they only confirm
what the metadata supports and never assert a scholar's personal appraisal.
Honor verification must point at the granting organization's official list; a
scholar name or a well-known institution alone never establishes an honor.
"""

from __future__ import annotations

import re
from typing import Any

from .enums import AUTHOR_OVERLAP_STATES, STRICT_HONORS
from .models import CiterIdentity, HonorRecord

_FIRST_INITIAL = re.compile(r"\b([A-Z])[a-z]*\b")
_SURNAME_RE = re.compile(r"^[A-Za-zÀ-ÿ'.-]+$")


def _surname(name: str) -> str:
    tokens = [token for token in re.split(r"\s+", name.strip()) if token]
    if not tokens:
        return ""
    return tokens[-1].casefold()


def _first_letter(name: str) -> str:
    stripped = name.strip()
    if not stripped:
        return ""
    return stripped[0].casefold()


def _same_person(name_a: str, name_b: str) -> bool:
    """Conservative name match: identical surname and matching first initial."""
    a, b = name_a.strip().casefold(), name_b.strip().casefold()
    if a == b:
        return True
    sa, sb = _surname(a), _surname(b)
    if not sa or not sb or sa != sb:
        return False
    return _first_letter(a) == _first_letter(b)


def classify_author_overlap(target_authors: list[dict[str, Any]], citing_authors: list[dict[str, Any]]) -> str:
    """Return the agreed author-overlap state for one relation.

    Uses names only; missing external IDs keep the result conservative.
    """
    target_names = [str(author.get("name", "")).strip() for author in target_authors if str(author.get("name", "")).strip()]
    citing_names = [str(author.get("name", "")).strip() for author in citing_authors if str(author.get("name", "")).strip()]
    if not citing_names:
        return "overlap_unknown"
    target_full = [name.casefold() for name in target_names]
    for name in citing_names:
        if name.casefold() in target_full:
            # The target scholar (including "Lu Chen") appears in the citing byline.
            return "target_author_self_citation"
    if any(_same_person(tname, cname) for tname in target_names for cname in citing_names):
        # Could be the target scholar under a name variant; keep it self-cited but
        # the caller should note that external IDs were not compared.
        return "target_author_self_citation"
    # No surname/initial overlap with the target byline within the matched set.
    return "no_overlap_confirmed"


def build_citer_identity(citing_authors: list[dict[str, Any]]) -> CiterIdentity:
    authors = [dict(author) for author in citing_authors]
    names = [str(author.get("name", "")).strip() for author in authors if bool(str(author.get("name", "")).strip())]
    institutions: list[str] = []
    for author in authors:
        for institution in (author.get("institutions") or []):
            if isinstance(institution, str) and institution.strip() and institution.strip() not in institutions:
                institutions.append(institution.strip())
    return CiterIdentity(
        author_names=names,
        institutions=institutions,
        disambiguation_status="unknown",
        disambiguation_note="Name/institution copied from A's source metadata; not independently re-verified.",
        honors_review_status="not_started",
        note="Honors require an official grantor source and are not inferred from a name or institution.",
    )


def verify_honor(
    identity: CiterIdentity,
    *,
    author_name: str,
    title: str,
    organization: str,
    year: int,
    temporal_context: str,
    evidence_url: str,
    verified: bool = True,
) -> CiterIdentity:
    """Attach one honor with an official evidence URL and the award year.

    ``title`` must be in the strict list (Nobel, Turing, Academician, ACL/IEEE/
    ACM/ISCA Fellow); other honors are recorded only via the general note path
    and never inflated into the strict list.
    """
    if title not in STRICT_HONORS:
        identity.note = (identity.note or "") + f" | Non-strict honor '{title}' for {author_name} kept as background only."
        return identity
    if not evidence_url or evidence_url.strip() == "":
        raise ValueError("A verified honor requires the official grantor evidence_url")
    if year is None:
        raise ValueError("A verified honor requires its award year")
    if temporal_context not in {"current", "at_publication", "both", "unknown"}:
        raise ValueError("temporal_context must be agreed")
    identity.honors = identity.honors + [HonorRecord(
        title=title, organization=organization, year=year, temporal_context=temporal_context,
        verified=verified, evidence_url=evidence_url,
        note=f"Official grantor source for {author_name}; current honor is not back-filled to publication time.",
    )]
    identity.honors_review_status = "verified"
    identity.disambiguation_status = "partial" if identity.disambiguation_status in {"unknown", "unverified"} else identity.disambiguation_status
    return identity
