from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from scholar_a.models import Paper


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_discovery_depth.py"
SPEC = importlib.util.spec_from_file_location("compare_discovery_depth", SCRIPT)
depth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(depth)


def oa_paper(number, target_number, *, year=2023, pdf=False, references=True):
    return {
        "id": f"https://openalex.org/W{10000 + target_number * 100 + number}",
        "doi": f"https://doi.org/10.5555/target-{target_number}-citing-{number}",
        "title": f"Citing {target_number} paper {number:02}", "publication_year": year,
        "authorships": [{"author": {"display_name": f"Researcher {number}"}}],
        "primary_location": {"pdf_url": f"https://example.org/{target_number}-{number}.pdf" if pdf else None},
        "referenced_works": [f"https://openalex.org/W{target_number}"] if references else [],
    }


def write_envelope(path, data, run_id="frozen-experiment"):
    path.write_text(json.dumps({"schema_version": "0.1", "run_id": run_id,
                               "created_at": "2026-12-05T00:00:00Z", "data": data}), encoding="utf-8")


@pytest.fixture
def frozen_run(tmp_path):
    directory = tmp_path / "source-run"
    directory.mkdir()
    targets, snapshots, anchors = [], {}, []

    def add(name, response, target):
        snapshots[f"A{len(snapshots)+1:04}"] = {
            "operation": {"operation": name, "target": target, "time": "2026-12-05T00:00:00Z", "status": "ok"},
            "response": response,
        }

    for number, doi in enumerate(depth.DEEP_LIMITS, start=1):
        target = Paper(paper_id=f"doi:{doi}", title=f"Target {number}", year=2021,
                       external_ids={"doi": doi, "openalex": f"W{number}", "semantic_scholar": f"s2-{number}"})
        targets.append(target.model_dump())
        anchors.append({"doi": doi, "aliases": [f"Alias {number}"]})
        papers = [oa_paper(i, number, year=None if i == 0 else (2026 if i >= 20 else 2023), pdf=i >= 20) for i in range(25)]
        add(f"citing_openalex_{target.paper_id}", {"results": papers, "complete": False, "reason": "limit_reached", "total": 1000, "pages": 5}, target.paper_id)
        add(f"citing_s2_{target.paper_id}", {"data": [
            {"citingPaper": {"paperId": f"s2-citing-{number}-1", "title": papers[1]["title"], "year": 2023,
                             "externalIds": {"DOI": f"10.5555/target-{number}-citing-1"}}},
            {"citingPaper": {"paperId": f"s2-new-{number}", "title": f"S2 extra {number}", "year": 2024,
                             "externalIds": {"DOI": f"10.5555/s2-extra-{number}"},
                             "openAccessPdf": {"url": f"https://example.org/s2-{number}.pdf"}}},
        ]}, target.paper_id)
        add(f"search_openalex_{target.paper_id}_Alias {number}", {
            "results": [oa_paper(90, number, year=2020, pdf=True, references=False)], "complete": True,
        }, target.paper_id)
    config = {"cutoff_date": "2026-12-05", "candidate_limit": 99, "deep_read_limit": 99,
              "discovery_limit": 500, "source_page_size": 100, "discovery_max_pages": 5,
              "deep_read_limits": {}, "anchors": anchors, "run_role": "experiment"}
    write_envelope(directory / "representative_papers.json", targets)
    write_envelope(directory / "source_snapshots.json", snapshots)
    write_envelope(directory / "run_config.json", config)
    return directory


def test_one_factor_replay_preserves_fixed_sources_and_selection_budgets(frozen_run):
    before = {p.name: p.read_bytes() for p in frozen_run.iterdir()}
    original_getenv = os.getenv

    def no_credentials(name, *args):
        if name in {"OPENALEX_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "S2_API_KEY", "SCHOLAR_HTTP_PROXY"}:
            raise AssertionError("Credentials read")
        return original_getenv(name, *args)

    with patch("scholar_a.pipeline.Pipeline.__init__", side_effect=AssertionError("Real initializer called")), \
         patch("scholar_a.pipeline.os.getenv", side_effect=no_credentials), \
         patch("httpx.Client.request", side_effect=AssertionError("Network attempted")):
        result = depth.build_comparison(frozen_run)
    assert result["derived_experiment"] is True
    assert result["network_attempts"] == 0
    assert result["reads_credentials"] is False
    assert result["modifies_formal_queue"] is False
    assert result["design"]["same_fixed_operation_responses"] is True
    assert result["design"]["four_team_targets_present"] is True
    assert result["source"]["input_sha256"] == {name: hashlib.sha256(value).hexdigest() for name, value in before.items()}
    assert before == {p.name: p.read_bytes() for p in frozen_run.iterdir()}
    for arm, raw_count, unique_count in (("first_20", 20, 22), ("full_saved", 25, 27)):
        variant = result["variants"][arm]
        assert variant["totals"]["selected"] == 80
        assert variant["totals"]["deep"] == 30
        for target_id, group in variant["per_target"].items():
            assert group["metrics"]["unique"] == unique_count
            assert group["metrics"]["selected"] == 20
            assert group["metrics"]["deep"] == depth.DEEP_LIMITS[target_id.removeprefix("doi:")]
            oa = next(event for event in group["raw_inputs"] if event["operation"].startswith("citing_openalex_"))
            assert oa["raw_range"]["saved_rows"] == 25
            assert oa["raw_range"]["replayed_rows"] == raw_count
            assert oa["raw_range"]["saved_pages"] == 5
            assert oa["raw_range"]["saved_complete"] is False
            assert group["metrics"]["unknownchrono"] == 1
            assert group["metrics"]["year_distributions"]["unique"]["unknown"] == 1
    assert all(change["selected"]["added"] and change["selected"]["removed"] for change in result["selection_changes"].values())
    assert all(change["deep"]["added"] and change["deep"]["removed"] for change in result["selection_changes"].values())
    assert all(" <- " in relation for changes in result["selection_changes"].values() for relation in changes["deep"]["added"])


def test_missing_target_resolution_is_not_replaced_with_fake_success(frozen_run):
    path = frozen_run / "representative_papers.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    target_id = saved["data"][0]["paper_id"]
    saved["data"][0]["external_ids"].pop("openalex")
    path.write_text(json.dumps(saved), encoding="utf-8")
    result = depth.build_comparison(frozen_run)
    for arm in result["variants"].values():
        inputs = arm["per_target"][target_id]["raw_inputs"]
        resolve = next(event for event in inputs if event["operation"].startswith("resolve_openalex_target_"))
        assert resolve["status"] == "unavailable"
        assert resolve["reason"] == "snapshot_missing"
        assert not any(event["operation"].startswith("citing_openalex_") for event in inputs)
        assert any(issue["reason"] == "snapshot_missing" for issue in arm["issues"])
    assert result["selection_changes"][target_id]["selected"]["added"] == []


def test_saved_resolution_is_used_and_mismatched_identity_stays_unresolved(frozen_run):
    paper_path = frozen_run / "representative_papers.json"
    snapshot_path = frozen_run / "source_snapshots.json"
    papers = json.loads(paper_path.read_text(encoding="utf-8"))
    snapshots = json.loads(snapshot_path.read_text(encoding="utf-8"))
    target = papers["data"][0]
    target["external_ids"].pop("openalex")
    name = f"resolve_openalex_target_{target['paper_id']}"
    snapshots["data"]["resolve"] = {"operation": {"operation": name, "target": target["paper_id"]}, "response": {
        "id": "https://openalex.org/W1", "doi": f"https://doi.org/{target['external_ids']['doi']}", "title": target["title"], "publication_year": 2021,
    }}
    paper_path.write_text(json.dumps(papers), encoding="utf-8")
    snapshot_path.write_text(json.dumps(snapshots), encoding="utf-8")
    result = depth.build_comparison(frozen_run)
    assert result["variants"]["full_saved"]["per_target"][target["paper_id"]]["metrics"]["unique"] == 27
    snapshots["data"]["resolve"]["response"]["doi"] = "https://doi.org/10.5555/unrelated"
    snapshot_path.write_text(json.dumps(snapshots), encoding="utf-8")
    mismatch = depth.build_comparison(frozen_run)
    assert any(issue["reason"] == "target_lookup_mismatch" for issue in mismatch["variants"]["full_saved"]["issues"])


@pytest.mark.parametrize("mutation", ["mixed_run_ids", "duplicate_operation", "unknown_target"])
def test_ambiguous_input_is_rejected(frozen_run, mutation):
    if mutation == "mixed_run_ids":
        path = frozen_run / "run_config.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["run_id"] = "different-run"
    elif mutation == "duplicate_operation":
        path = frozen_run / "source_snapshots.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["data"]["duplicate"] = copy.deepcopy(next(iter(saved["data"].values())))
    else:
        path = frozen_run / "representative_papers.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["data"][0]["external_ids"]["doi"] = "10.5555/unknown"
    path.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(ValueError):
        depth.build_comparison(frozen_run)


def test_cli_writes_only_new_report_outside_runs(frozen_run, tmp_path):
    output = tmp_path / "reports" / "comparison.json"
    assert depth.main(["--run-dir", str(frozen_run), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["derived_experiment"] is True
    preserved = output.read_bytes()
    with pytest.raises(SystemExit):
        depth.main(["--run-dir", str(frozen_run), "--output", str(output)])
    assert output.read_bytes() == preserved
    with pytest.raises(SystemExit):
        depth.main(["--run-dir", str(frozen_run), "--output", str(frozen_run / "citing_papers.json")])
    assert not (frozen_run / "citing_papers.json").exists()
