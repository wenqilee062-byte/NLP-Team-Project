"""Prompt templates for the optional LLM classification and honor verification.

The first-round run uses deterministic rules only and does not call a paid model;
these templates are ready for the provisioned-model comparison described in the
shared plan (around ten human-checked citation contexts) and are not used to
fabricate evidence. Provider/model ids are filled at that point.
"""

from __future__ import annotations

import json
from typing import Any

from .enums import CITATION_LABELS

_LABELS_LINE = ", ".join(f"\"{label}\"" for label in CITATION_LABELS)


def citation_intent_system() -> str:
    return (
        "You classify the purpose of one citation in a scientific paper's text. "
        "Work only from the provided passage; do not use outside knowledge or memory. "
        "A label may be selected only when the passage actually supports it. "
        "Allowed labels: " + _LABELS_LINE + ". "
        "Return a JSON object with keys exactly: labels (list of allowed labels, or null "
        "when you cannot determine the purpose), unknown_reason (non-empty when labels "
        "is null), and rationale (one sentence). Never emit an empty labels list to mean "
        "no label; use null plus unknown_reason. Only using a dataset is not adopting a "
        "method; a background mention is not a positive appraisal.",
    )


def citation_intent_user(passage: str, aliases: list[str], section: str = "") -> str:
    return (
        "Target work aliases: " + ", ".join(aliases) + ".\n"
        "Section hint (may be empty): " + section + "\n"
        "Passage:\n\"\"\"\n" + passage + "\n\"\"\"\n"
        "Classify the citation purpose. Return JSON only."
    )


def honor_verification_user(author_name: str, institution: str = "") -> str:
    return (
        "Verify whether the author \"" + author_name + "\""
        + (f" (affiliation: {institution})" if institution else "")
        + " holds any of: Nobel Laureate, Turing Award, Academician, ACL Fellow, "
        "IEEE Fellow, ACM Fellow, ISCA Fellow. You must cite the official granting "
        "organization's list URL for any claim. Current titles must not be back-filled "
        "to the paper's publication year. Return JSON with: found (bool), honors (list "
        "of {title, organization, year, url}), and note."
    )


def parse_json_response(content: str) -> dict[str, Any]:
    """Parse a model JSON reply defensively; malformed replies are reported, not guessed."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Model reply is not a JSON object")
    parsed = json.loads(text[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Model reply JSON is not an object")
    return parsed
