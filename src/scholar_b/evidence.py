"""Worksheet-to-evidence mapping and evidence numbering.

The formal record's ``paper_id`` is the target paper id (worksheet
``target_paper_id``); the original citing-record id is preserved as
``source_paper_id``. Evidence ids (``E01``, ``E02``, ...) are assigned only to the
records that actually established evidence (``verified``/``partial``); unavailable
or failed relations stay ``evidence_id=null`` and can never be counted as evidence.
"""

from __future__ import annotations

from typing import Sequence

from .models import Evidence, EvidencePosition, ProcessStep

__all__ = ["assign_evidence_ids", "worksheet_to_evidence", "process_entries"]


def assign_evidence_ids(records: Sequence[Evidence]) -> list[Evidence]:
    """Number verified/partial records sequentially as E01, E02, ... in-place order."""
    counter = 0
    numbered: list[Evidence] = []
    for record in records:
        if record.check_status in {"verified", "partial"}:
            counter += 1
            record = record.with_updates(evidence_id=f"E{counter:02d}")
        numbered.append(record)
    return numbered


def worksheet_to_evidence(row: dict) -> Evidence:
    """Build the formal evidence record from one exported worksheet row."""
    position = EvidencePosition(
        pdf_page=row.get("pdf_page"),
        printed_page=row.get("printed_page"),
        section=row.get("section"),
    )
    return Evidence(
        paper_id=row["target_paper_id"],
        citing_id=row["citing_id"],
        source_paper_id=row["paper_id"],
        source_run_id=row["source_run_id"],
        check_status=row.get("check_status"),
        relation_verified=row.get("relation_verified"),
        labels=row.get("labels"),
        unknown_reason=row.get("unknown_reason"),
        include_in_main=row.get("include_in_main"),
        inclusion_reason=row.get("inclusion_reason"),
        quote=row.get("quote"),
        context_summary=row.get("context_summary"),
        position=position,
        version=row.get("version"),
        check_scope=row.get("check_scope"),
        source_url=row.get("url"),
        author_overlap=row.get("author_overlap"),
        chronology_status=row.get("chronology_status"),
        reviewer=row.get("reviewer"),
        reviewed_at=row.get("reviewed_at"),
        notes=row.get("notes"),
    )


def process_entries(steps: Sequence[ProcessStep]) -> list[dict]:
    return [step.model_dump(mode="json") for step in steps]
