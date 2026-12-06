import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from scholar_a.cli import load_config
from scholar_a.http import JsonHttpClient
from scholar_a.models import Envelope, Paper

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("api_cost", ROOT / "scripts/measure_member_a_api_cost.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_plan_matches_frozen_four_targets_and_strategy_subsets():
    papers = Envelope[list[Paper]].model_validate_json((ROOT / "data/20261206-enriched/representative_papers.json").read_bytes()).data
    plan = module.build_plan(papers, load_config(ROOT / "configs/chen_lu.toml"))
    assert len(plan) == 14
    assert len({r["operation_id"] for r in plan}) == 14
    assert {s: sum(s in r["strategies"] for r in plan) for s in module.STRATEGIES} == {
        "baseline": 4, "multisource": 8, "enhanced": 14}
    assert {r["kind"] for r in plan[:4]} == {"oa_incoming", "s2_incoming", "oa_search"}
    assert all(r["limit"] == (5 if r["kind"] == "oa_search" else 20) for r in plan)


def plan():
    return [{"operation_id": "C01", "kind": "oa_search", "source": "openalex", "query": "one",
             "limit": 5, "strategies": ["enhanced"], "target_paper_id": "doi:10.1/one"}]


def test_cold_then_warm_records_real_request_and_identical_response(tmp_path):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"results": [], "meta": {"count": 0}}))
    with JsonHttpClient(tmp_path, transport=transport, retries=0) as client:
        cold = module.execute_plan(plan(), client)
    with JsonHttpClient(tmp_path, offline=True, max_requests=0) as client:
        warm = module.execute_plan(plan(), client)
    assert cold["network_attempts"] == 1 and cold["cache_hits"] == 0
    assert warm["network_attempts"] == 0 and warm["cache_hits"] == 1
    assert module.compare_replay(cold, warm)["all_operations_successful_and_identical"] is True
    assert cold["operations"][0]["http_status_counts"] == {"200": 1}


def test_rate_limit_not_retried_or_hidden_by_offline_cache_miss(tmp_path):
    transport = httpx.MockTransport(lambda request: httpx.Response(429, headers={"Retry-After": "1000"}))
    with JsonHttpClient(tmp_path, transport=transport, retries=0) as client:
        cold = module.execute_plan(plan(), client)
    with JsonHttpClient(tmp_path, offline=True, max_requests=0) as client:
        warm = module.execute_plan(plan(), client)
    assert cold["network_attempts"] == 1
    assert cold["operations"][0]["error_code"] == "http_429"
    assert warm["operations"][0]["error_code"] == "offline_cache_miss"
    comparison = module.compare_replay(cold, warm)
    assert comparison["all_operations_successful_and_identical"] is False
    assert comparison["observed_workload_speed_ratio"] is None


def test_attribution_reuses_shared_operation_without_changing_total(tmp_path):
    rows = plan()
    rows[0]["strategies"] = list(module.STRATEGIES)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"results": [], "meta": {"count": 0}}))
    with JsonHttpClient(tmp_path, transport=transport, retries=0) as client:
        result = module.execute_plan(rows, client)
    attributed = module.attribute_costs(result)
    assert result["network_attempts"] == 1
    assert all(attributed[s]["network_attempts"] == 1 for s in module.STRATEGIES)
    assert all(attributed[s]["successful_operations"] == 1 for s in module.STRATEGIES)


def test_replay_rejects_changed_operation_order():
    with pytest.raises(ValueError, match="order differs"):
        module.compare_replay({"operations": [{"operation_id": "one"}]}, {"operations": [{"operation_id": "two"}]})


def test_output_refuses_overwrite(tmp_path):
    sentinel = tmp_path / "untouched.json"
    sentinel.write_text("preserve")
    with pytest.raises(SystemExit) as exc:
        module.main(["--output", str(tmp_path)])
    assert exc.value.code == 2
    assert sentinel.read_text() == "preserve"
