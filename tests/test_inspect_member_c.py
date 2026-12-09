"""Regression checks for C's denominators and relation joins."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("inspect_member_c", Path(__file__).resolve().parents[1] / "scripts/inspect_member_c.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def inputs():
    reps = [{"paper_id": "a", "title": "A"}, {"paper_id": "b", "title": "B"}]
    groups = {t: [{"target_paper_id": t, "citing_id": "shared", "candidate_selected": True,
                   "selected_for_deep_read": True, "relation_status": "database_confirmed"}] for t in ("a", "b")}
    reviews = [{"target_paper_id": t, "citing_id": "shared", "status": "not_started", "check_status": None} for t in ("a", "b")]
    return reps, groups, reviews


def test_cross_target_relations_are_not_unique_papers_or_evidence():
    result = module.summarize(*inputs(), [])
    assert result["candidates"]["relations"] == 2
    assert result["candidates"]["unique_citing_record_ids"] == 1
    assert result["review_state"]["verified"] == 0
    assert result["review_state"]["positive_impact_assessment"] is None


def test_duplicate_relation_rejected():
    reps, groups, reviews = inputs()
    groups["a"].append(dict(groups["a"][0]))
    with pytest.raises(ValueError, match="Duplicate relation"):
        module.summarize(reps, groups, reviews, [])


def test_missing_review_cannot_silently_reduce_denominator():
    reps, groups, reviews = inputs()
    with pytest.raises(ValueError, match="exactly"):
        module.summarize(reps, groups, reviews[:1], [])


def test_abstract_supplement_uses_joint_key_and_requires_source():
    extra = [{"target_paper_id": "a", "citing_id": "shared", "status": "source_abstract_available", "abstract": "text", "source_url": "https://example.org"}]
    result = module.summarize(*inputs(), extra)
    assert result["candidates"]["abstract_available_with_supplements"] == 1
    extra[0]["source_url"] = None
    assert module.summarize(*inputs(), extra)["candidates"]["abstract_available_with_supplements"] == 0
