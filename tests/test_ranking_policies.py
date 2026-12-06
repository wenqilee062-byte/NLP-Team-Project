from __future__ import annotations

from collections import Counter
import importlib.util
import json
from pathlib import Path
import random
from unittest.mock import patch

import pytest

from scholar_a.models import Author, CitingPaper, Paper
from scholar_a.ranking import select_candidates


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_ranking_policies.py"
SPEC = importlib.util.spec_from_file_location("compare_ranking_policies", SCRIPT)
ranking = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ranking)


def paper(identifier, year, *, title=None, confirmed=True, link=True, target="target"):
    return CitingPaper(
        paper_id=f"doi:10.5555/{identifier}", citing_id=f"doi:10.5555/{identifier}", target_paper_id=target,
        title=title or f"Paper {identifier}", year=year,
        authors=[Author(name="Same metadata author")], external_ids={"doi": f"10.5555/{identifier}"},
        relation_status="database_confirmed" if confirmed else "needs_verification",
        chronological_order="later" if year is not None else "unknown",
        full_text_candidates=[f"https://example.org/{identifier}.pdf"] if link else [],
    )


def selected(rows):
    return [row for row in rows if row.candidate_selected]


def test_no_recency_removes_only_the_descending_year_tiebreak():
    rows = [paper("old", 2020, title="Alpha"), paper("new", 2026, title="Zulu")]
    before = [row.model_dump() for row in rows]
    current = ranking.select_policy(rows, "current", limit=1)
    no_recency = ranking.select_policy(rows, "no_recency_tiebreak", limit=1)
    assert selected(current)[0].year == 2026
    assert selected(no_recency)[0].year == 2020
    assert [row.model_dump() for row in rows] == before


def test_no_recency_keeps_unseen_year_preference_ahead_of_fulltext():
    rows = [paper("a", 2025, title="Alpha"), paper("b", 2025, title="Beta"),
            paper("old", 2020, title="Zulu", link=False)]
    chosen = selected(ranking.select_policy(rows, "no_recency_tiebreak", limit=2))
    assert [p.year for p in chosen] == [2025, 2020]
    assert not chosen[1].full_text_candidates


def test_year_balanced_round_robin_is_deterministic_with_ascending_partial_cycle():
    rows = [paper(f"{year}-{number}", year) for year in (2020, 2021, 2022) for number in range(10)]
    chosen = selected(ranking.select_policy(rows, "year_balanced", limit=8, deep_read_limit=5))
    assert [p.year for p in chosen] == [2020, 2021, 2022, 2020, 2021, 2022, 2020, 2021]
    assert Counter(p.year for p in chosen) == {2020: 3, 2021: 3, 2022: 2}
    assert Counter(p.year for p in chosen if p.selected_for_deep_read) == {2020: 2, 2021: 2, 2022: 1}
    random.Random(37).shuffle(rows)
    reordered = selected(ranking.select_policy(rows, "year_balanced", limit=8, deep_read_limit=5))
    assert [p.citing_id for p in reordered] == [p.citing_id for p in chosen]


def test_year_balanced_handles_exhausted_buckets_and_unknown_years_explicitly():
    rows = [paper("old-only", 2020)] + [paper(f"{year}-{n}", year) for year in (2021, 2022) for n in range(10)]
    rows.append(paper("unknown", None, title="AAA unknown"))
    chosen = selected(ranking.select_policy(rows, "year_balanced", limit=8))
    assert Counter(p.year for p in chosen) == {2020: 1, 2021: 4, 2022: 3}
    assert all(p.year is not None for p in chosen)
    exhausted = selected(ranking.select_policy(rows, "year_balanced", limit=22))
    assert exhausted[-1].year is None


@pytest.mark.parametrize("policy", ranking.POLICIES)
def test_relation_priority_and_deep_rule_do_not_change(policy):
    rows = [paper("known", 2020, link=False), paper("unknown", None),
            paper("unconfirmed", 2026, confirmed=False)]
    ranked = ranking.select_policy(rows, policy, limit=3, deep_read_limit=1)
    chosen = selected(ranked)
    assert [p.relation_status for p in chosen[:2]] == ["database_confirmed"] * 2
    deep = [p for p in ranked if p.selected_for_deep_read]
    assert len(deep) == 1
    assert deep[0].citing_id.endswith("unknown")
    assert all(p.candidate_selected and p.relation_status == "database_confirmed" for p in deep)


@pytest.mark.parametrize("policy", ranking.POLICIES)
def test_same_deduplication_and_relation_statuses_are_preserved(policy):
    original = paper("same", 2023)
    duplicate = original.model_copy(deep=True)
    duplicate.full_text_candidates = ["https://example.org/alternate.pdf"]
    unknown = paper("needs-check", 2024, confirmed=False)
    ranked = ranking.select_policy([original, duplicate, unknown], policy, limit=20, deep_read_limit=10)
    assert len(ranked) == 2
    assert next(p for p in ranked if p.citing_id == original.citing_id).full_text_candidates == original.full_text_candidates + duplicate.full_text_candidates
    assert next(p for p in ranked if p.citing_id == unknown.citing_id).relation_status == "needs_verification"
    assert sum(p.selected_for_deep_read for p in ranked) == 1


def test_title_type_hints_are_literal_multilabel_clues_not_document_types():
    assert ranking.title_type_hints("A Survey and Benchmark Dataset") == [
        "survey_title_hint", "benchmark_title_hint", "dataset_or_corpus_title_hint",
    ]
    # A known book can have no book/chapter keyword: do not label it an article.
    assert ranking.title_type_hints("Neural Approaches to Conversational Information Retrieval") == ["no_type_hint"]


def save_envelope(path, data, run_id="frozen-ranking-experiment"):
    path.write_text(json.dumps({"schema_version": "0.1", "run_id": run_id,
                               "created_at": "2026-12-06T00:00:00Z", "data": data}), encoding="utf-8")


@pytest.fixture
def frozen_run(tmp_path):
    directory = tmp_path / "frozen-run"
    directory.mkdir()
    targets, groups, limits = [], {}, {}
    for index, (doi, deep_limit) in enumerate(ranking.DEEP_LIMITS.items()):
        target = Paper(paper_id=f"doi:{doi}", title=f"Target {index}", external_ids={"doi": doi})
        targets.append(target.model_dump())
        rows = [paper(f"{index}-{n:02}", 2021 + n % 6, target=target.paper_id,
                      title=f"{'Survey' if n == 0 else 'Paper'} {index}-{n:02}") for n in range(30)]
        groups[target.paper_id] = [p.model_dump() for p in select_candidates(rows, 20, deep_limit)]
        limits[target.paper_id] = deep_limit
    save_envelope(directory / "representative_papers.json", targets)
    save_envelope(directory / "citing_papers.json", groups)
    save_envelope(directory / "manifest.json", {
        "run_role": "experiment", "cutoff_date": "2026-12-05", "candidate_selected": 80,
        "selected_for_deep_read": 30, "per_target_deep_read_limits": limits, "total_deep_read_limit": 30,
    })
    return directory


def test_report_reproduces_saved_current_selection_and_keeps_allocation_and_inputs(frozen_run):
    before = {p.name: p.read_bytes() for p in frozen_run.iterdir()}
    with patch("httpx.Client.request", side_effect=AssertionError("Network attempted")):
        report = ranking.build_comparison(frozen_run)
    assert report["derived_experiment"] is True
    assert report["current_reproduces_saved_80_30"] is True
    assert report["all_policies_share_identical_pool"] is True
    assert report["network_attempts"] == report["model_calls"] == 0
    assert report["modifies_formal_queue"] is False
    assert report["pool_metrics"]["relations"] == 120
    for policy in report["policies"].values():
        assert policy["candidate_metrics"]["relations"] == 80
        assert policy["deep_metrics"]["relations"] == 30
        for target_id, group in policy["per_target"].items():
            assert group["candidate_metrics"]["relations"] == 20
            assert group["deep_metrics"]["relations"] == ranking.DEEP_LIMITS[target_id.removeprefix("doi:")]
            assert set(group["deep_relation_ids"]) <= set(group["candidate_relation_ids"])
    assert len({p["input_citing_papers_sha256"] for p in report["policies"].values()}) == 1
    assert report["comparisons"]["current_to_no_recency_tiebreak"]["candidate_ids_added"] > 0
    assert before == {p.name: p.read_bytes() for p in frozen_run.iterdir()}


@pytest.mark.parametrize("mutation", ["mixed_run", "wrong_target", "duplicate_row", "delivery_role", "current_drift"])
def test_invalid_or_changed_source_is_rejected(frozen_run, mutation):
    filename = "manifest.json" if mutation in {"mixed_run", "delivery_role"} else "citing_papers.json"
    path = frozen_run / filename
    envelope = json.loads(path.read_text(encoding="utf-8"))
    if mutation == "mixed_run":
        envelope["run_id"] = "other-run"
    elif mutation == "delivery_role":
        envelope["data"]["run_role"] = "delivery"
    else:
        rows = next(iter(envelope["data"].values()))
        if mutation == "wrong_target":
            rows[0]["target_paper_id"] = "wrong"
        elif mutation == "duplicate_row":
            rows.append(dict(rows[0]))
        else:
            old = next(p for p in rows if p["candidate_selected"] and not p["selected_for_deep_read"])
            new = next(p for p in rows if not p["candidate_selected"])
            old["candidate_selected"], new["candidate_selected"] = False, True
    path.write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(ValueError):
        ranking.build_comparison(frozen_run)


def test_cli_rejects_overwrite_and_run_or_handoff_destinations(frozen_run, tmp_path):
    output = tmp_path / "comparison.json"
    assert ranking.main(["--run-dir", str(frozen_run), "--output", str(output)]) == 0
    preserved = output.read_bytes()
    with pytest.raises(SystemExit):
        ranking.main(["--run-dir", str(frozen_run), "--output", str(output)])
    assert output.read_bytes() == preserved
    with pytest.raises(SystemExit):
        ranking.main(["--run-dir", str(frozen_run), "--output", str(frozen_run / "new.json")])
    handoff = tmp_path / "handoff"
    handoff.mkdir()
    (handoff / "reading_queue.json").write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit):
        ranking.main(["--run-dir", str(frozen_run), "--output", str(handoff / "new.json")])
    assert not (handoff / "new.json").exists()
