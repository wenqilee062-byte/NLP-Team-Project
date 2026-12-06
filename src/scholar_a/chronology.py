"""Compare explicitly sourced publication versions without changing paper metadata.

Month/year dates denote uncertainty intervals. Their computed bounds are NOT
assertions that a work was published on the first or last day of that interval.
Callers must select and label the versions being compared; this module neither
chooses a preferred version nor verifies a citation edge or citation sentiment.
"""

from calendar import monthrange
from datetime import date
import re
from typing import Literal, TypedDict


DatePrecision = Literal["year", "month", "day", "unknown"]


class SourceDateInterval(TypedDict):
    value: str | None
    precision: DatePrecision
    start: str | None
    end: str | None
    source: str
    version: str


class ChronologySource(TypedDict):
    role: Literal["citing", "target"]
    url: str
    version: str


class ChronologyAnnotation(TypedDict):
    status: Literal["later", "earlier", "overlap", "unknown"]
    basis: str
    citing_interval: SourceDateInterval | None
    target_interval: SourceDateInterval | None
    sources: list[ChronologySource]


def source_date_interval(
    value: str | None,
    *,
    source: str,
    version: str,
    precision: DatePrecision | None = None,
) -> SourceDateInterval:
    """Turn a source date (YYYY, YYYY-MM, YYYY-MM-DD or None) into bounds.

    ``source`` is the evidence URL and ``version`` is an explicit label such as
    ``formal_publication`` or ``arxiv_v1_submission``. No day is fabricated in
    ``value``. Supplying an incompatible precision or invalid date raises
    ValueError rather than silently repairing source metadata. None means that
    the identified source does not supply a usable date.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source evidence URL must be non-empty")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("version must be explicitly identified")
    if value is None:
        if precision not in (None, "unknown"):
            raise ValueError("a missing date can only have unknown precision")
        return {
            "value": None, "precision": "unknown", "start": None, "end": None,
            "source": source, "version": version,
        }
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}(?:-\d{2}){0,2}", value):
        raise ValueError("source date must be YYYY, YYYY-MM, YYYY-MM-DD or None")
    parts = [int(part) for part in value.split("-")]
    actual_precision: DatePrecision = {1: "year", 2: "month", 3: "day"}[len(parts)]
    if precision is not None and precision != actual_precision:
        raise ValueError("precision must match the original source date")
    year = parts[0]
    if len(parts) == 1:
        start, end = date(year, 1, 1), date(year, 12, 31)
    elif len(parts) == 2:
        month = parts[1]
        start = date(year, month, 1)
        end = date(year, month, monthrange(year, month)[1])
    else:
        start = end = date(*parts)
    return {
        "value": value, "precision": actual_precision,
        "start": start.isoformat(), "end": end.isoformat(),
        "source": source, "version": version,
    }


def _validated_copy(interval: SourceDateInterval | None) -> SourceDateInterval | None:
    if interval is None:
        return None
    try:
        canonical = source_date_interval(
            interval["value"], source=interval["source"],
            version=interval["version"], precision=interval["precision"],
        )
        if interval["start"] != canonical["start"] or interval["end"] != canonical["end"]:
            raise ValueError("interval bounds must match the source date and precision")
        return canonical
    except (KeyError, TypeError) as error:
        raise ValueError("interval must be produced by source_date_interval") from error


def compare_intervals(
    citing_interval: SourceDateInterval | None,
    target_interval: SourceDateInterval | None,
) -> ChronologyAnnotation:
    """Return an independent JSON-ready annotation; inputs are never mutated.

    Strictly disjoint inclusive intervals establish earlier/later order. Any
    shared day means overlap, including two exact dates on the same day.
    Missing evidence means unknown. Different version labels are allowed and
    remain visible in the result, so a preprint comparison cannot silently
    replace a comparison of formal publication dates.
    """
    citing = _validated_copy(citing_interval)
    target = _validated_copy(target_interval)
    sources: list[ChronologySource] = []
    for role, interval in (("citing", citing), ("target", target)):
        if interval is not None:
            sources.append({"role": role, "url": interval["source"], "version": interval["version"]})
    if citing is None or target is None or citing["start"] is None or target["start"] is None:
        status = "unknown"
        reason = "At least one source/version has no usable date interval."
    elif citing["start"] > target["end"]:
        status = "later"
        reason = "The citing interval begins after the target interval ends."
    elif citing["end"] < target["start"]:
        status = "earlier"
        reason = "The citing interval ends before the target interval begins."
    else:
        status = "overlap"
        reason = "The intervals overlap; their precision does not establish a strict order."
    citing_version = citing["version"] if citing is not None else "unspecified"
    target_version = target["version"] if target is not None else "unspecified"
    return {
        "status": status,
        "basis": (
            f"{reason} Citing version: {citing_version}; target version: {target_version}. "
            "Bounds express source date precision, not inferred publication days. "
            "Chronology alone does not verify a citation edge or its sentiment."
        ),
        "citing_interval": citing,
        "target_interval": target,
        "sources": sources,
    }
