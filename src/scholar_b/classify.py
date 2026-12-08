"""Citation-intent classification.

Deterministic, explainable rules are the offline default; the LLM adapter in
``prompts.py`` remains selectable for a provisioned model. Both share the same
closed label set and the same "unknown, never negative-by-default" contract.

The intended audience for the mapping below is member C, who writes it into the
design report's "system design / limitations" section; it also serves as the
classification rules specification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .enums import CITATION_LABELS

# Signal tables map a label to phrases that support (but do not prove) it. The
# phrases are match points; the final label still requires reading the whole
# sentence/context and may be multi-label. Ordering does not express precedence.
_SIGNALS: dict[str, tuple[str, ...]] = {
    "method_use": (
        "we adopt", "we use", "we utilize", "based on", "built upon", "as our backbone",
        "following ", "we implement", "we employ", "we incorporate", "integrate ",
        "backbone", "we leverage", "we follow",
    ),
    "method_extension": (
        "extend", "extension", "extended", "generalize", "generalizes", "generalizing",
        "generalized", "improve upon", "build upon", "on top of",
        "we enhance", "we adapt", "we further", "inspired by",
    ),
    "resource_reuse": (
        "dataset", "benchmark", "released", "publicly available", "we evaluate on",
        "we use the ", "corpus", "test set", "we conduct experiments on",
    ),
    "positive_appraisal": (
        "superior", "state-of-the-art", "state of the art", "outperform", "effective",
        "strong", "better performance", "high performance", "simple and effective",
        "powerful", "impressive", "notable",
    ),
    "background": (
        "related work", "recently", "previous work", "prior work", "has been studied",
        "have been proposed", "survey", "introduction", "in the literature",
        "a number of",
    ),
    "limitation": (
        "limitation", "suffer", "struggle", "fail", "weak", "however", "expensive",
        "cannot", "lack of", "drawback", "degrad", "less effective", "error propagation",
    ),
    "baseline_comparison": (
        "baseline", "compare", "compared to", "we compare", "comparison", "as a baseline",
        "we include", "in our experiments", "achieves", "for comparison",
    ),
}


@dataclass
class Classification:
    """Deterministic result. ``labels=None`` plus ``unknown_reason`` means unknown."""

    labels: list[str] | None
    unknown_reason: str | None
    matched_signals: dict[str, list[str]] = field(default_factory=dict)
    rationale: str = ""


def classify_context(context: str, *, section_header: str = "", aliases: list[str] | None = None) -> Classification:
    """Classify one citation context into the agreed multi-label set.

    Returns ``labels=None`` with a reason when no label can be supported rather
    than guessing. Background / limitation / baseline comparisons are real labels,
    but they never imply a positive appraisal.
    """
    text = " ".join((context or "").split())
    if not text.strip():
        return Classification(None, "Empty context; no citation passage to classify", {}, "no text")
    haystack = text.casefold()
    matched: dict[str, list[str]] = {}
    for label, phrases in _SIGNALS.items():
        for phrase in phrases:
            if phrase.casefold() in haystack:
                matched.setdefault(label, []).append(phrase)

    labels: list[str] = []
    # Direct adoption/extension phrases are the strongest positive-usage signals.
    if any(label in matched for label in ("method_use", "method_extension")):
        labels.append("method_use" if "method_use" in matched else "method_extension")
        if "method_extension" in matched and "method_use" in matched:
            # Keep both only when both families are explicitly present.
            labels = ["method_use", "method_extension"]
    elif "resource_reuse" in matched and _resource_reuse_is_primary(matched, text):
        labels.append("resource_reuse")

    if "positive_appraisal" in matched:
        labels.append("positive_appraisal")
    if "limitation" in matched:
        labels.append("limitation")
    if "baseline_comparison" in matched and "method_use" not in labels and "method_extension" not in labels:
        labels.append("baseline_comparison")
    if "background" in matched and not labels:
        labels.append("background")

    # Deduplicate preserving order and drop mutually weaker duplicates.
    labels = list(dict.fromkeys(labels))
    rationale = _rationalize(labels, matched, section_header)
    if not labels:
        return Classification(None, "No clear citation-purpose signal in the located context",
                             matched, rationale)
    return Classification(labels, None, matched, rationale)


def _resource_reuse_is_primary(matched: dict[str, list[str]], text: str) -> bool:
    # Using a released dataset/benchmark counts as resource reuse only when the
    # text points at the released artifact, not at the target method.
    return any("dataset" in phrase or "benchmark" in phrase or "released" in phrase
               or "publicly available" in phrase for phrase in matched.get("resource_reuse", []))


def _rationalize(labels: list[str], matched: dict[str, list[str]], section_header: str) -> str:
    parts = [f"section={section_header or 'unknown'}"]
    if not labels:
        parts.append("no supported label")
    else:
        parts.append("labels=" + ",".join(labels))
        parts.append("signals=" + "; ".join(f"{label}:{','.join(sorted(set(phrases)))}"
                                            for label, phrases in sorted(matched.items())))
    return " | ".join(parts)


def signal_table() -> dict[str, list[str]]:
    """Expose the phrase table for documentation and member C's design report."""
    return {label: list(phrases) for label, phrases in _SIGNALS.items()}


def allowed_labels() -> tuple[str, ...]:
    return CITATION_LABELS
