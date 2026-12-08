"""Closed enums shared by the B evidence and process models.

These values are the agreed contract recorded in ``docs/共同确认事项与推荐方案.md``
(section four) and must stay in sync with the worksheet enums in
``scholar_a.handoff``. A reconciliation test asserts the shared sets do not drift.
"""

from typing import Final

# Citation-intent labels (multi-label, nullable). ``null`` means "purpose
# unknown"; an empty list must never be used to imply "no label".
CITATION_LABELS: Final = (
    "positive_appraisal",
    "method_use",
    "method_extension",
    "resource_reuse",
    "background",
    "limitation",
    "baseline_comparison",
)

# Verification status. "not_started" is NOT a member: the worksheet expresses
# it via its own status field while check_status stays None.
CHECK_STATUSES: Final = (
    "verified",
    "partial",
    "full_text_unavailable",
    "parse_failed",
    "citation_not_located",
    "budget_stopped",
)

# Author-overlap classification, kept separate from citation intent.
AUTHOR_OVERLAP_STATES: Final = (
    "target_author_self_citation",
    "shared_coauthor",
    "no_overlap_confirmed",
    "overlap_unknown",
)

# Citer-honors review progress.
HONOR_REVIEW_STATUSES: Final = (
    "not_started",
    "verified",
    "partial",
    "unknown",
)

# Author-identity disambiguation result.
DISAMBIGUATION_STATUSES: Final = (
    "verified",
    "partial",
    "unverified",
    "unknown",
)

# Whether a verified honor applies to the scholar's status now, at the citing
# paper's publication time, both, or is unknown.
TEMPORAL_CONTEXT: Final = (
    "current",
    "at_publication",
    "both",
    "unknown",
)

# Reading scope used to reach a judgment, from the citation sentence outward.
CHECK_SCOPE_LEVELS: Final = (
    "citation_sentence",
    "citation_context",
    "paragraph",
    "related_work_section",
    "methods_section",
    "experiments_section",
    "full_paper",
    "not_located",
)

# Recognized, independently queryable honors for the strict scholar list.
STRICT_HONORS: Final = (
    "Nobel Laureate",
    "Turing Award",
    "Academician",
    "ACL Fellow",
    "IEEE Fellow",
    "ACM Fellow",
    "ISCA Fellow",
)
