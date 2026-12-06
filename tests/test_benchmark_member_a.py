"""Protocol and measurement-integrity tests, independent of live services."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/benchmark_member_a.py"
spec = importlib.util.spec_from_file_location("benchmark_member_a", SCRIPT)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def trial(strategy, block=1, position=1):
    return {
        "strategy": strategy, "phase": "measured", "block": block, "position": position,
        "counts": {"relations": 1, "database_confirmed": 1, "candidate_selected": 1, "selected_for_deep_read": 1},
        "per_target": {}, "semantic_sha256": {"citing_papers": "frozen-output"},
        "responses": [{"operation": "same-query", "target": "doi:x", "response_sha256": "same-payload"}],
        "process_wall_seconds": 2.0, "worker_execution_seconds": 1.0, "worker_cpu_seconds": .75,
        "manifest": {"network_attempts": 0, "cache_hits": 1, "duration_seconds": .5},
        "operation_counts": {"ok": 1}, "http_event_counts": {"cache_hit": 1},
        "http_events": [{"event": "cache_hit", "cache_key": "same-cache"}],
    }


def test_plan_balances_each_strategy_and_position_excluding_warmup():
    rows = benchmark.plan()
    assert len(rows) == 21
    assert sum(row["phase"] == "warmup" for row in rows) == 3
    measured = [row for row in rows if row["phase"] == "measured"]
    assert len({row["trial_id"] for row in rows}) == len(rows)
    for strategy in benchmark.STRATEGIES:
        assert sum(row["strategy"] == strategy for row in measured) == 6
        for position in (1, 2, 3):
            assert sum(row["strategy"] == strategy and row["position"] == position for row in measured) == 2
    assert len({tuple(row["strategy"] for row in measured if row["block"] == block) for block in range(1, 7)}) == 6


def test_env_does_not_inherit_secrets_proxy_or_pythonpath(monkeypatch):
    for name in ("OPENALEX_API_KEY", "S2_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "HTTPS_PROXY", "PYTHONPATH"):
        monkeypatch.setenv(name, "sensitive-value")
    environment = benchmark.clean_environment()
    assert "sensitive-value" not in environment.values()
    assert environment["PYTHONHASHSEED"] == "0"


def test_socket_guard_allows_ssl_import_but_blocks_connections():
    code = """
import importlib.util, socket
spec = importlib.util.spec_from_file_location('benchmark', %r)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.deny_network()
import ssl, httpx
for callback in (lambda: socket.socket(), lambda: socket.getaddrinfo('example.org', 443), lambda: socket.create_connection(('example.org', 443))):
    try:
        callback()
    except RuntimeError:
        pass
    else:
        raise AssertionError('Network guard failed')
""" % str(SCRIPT)
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=benchmark.clean_environment(), timeout=20)
    assert result.returncode == 0, result.stderr


def test_snapshot_hash_changes_if_payload_changes(tmp_path):
    path = tmp_path / "cache.json"
    record = {"schema_version": 1, "retrieved_at": "2026-12-05T00:00:00Z",
              "request": {"method": "GET", "url": "https://example.org"}, "response": {"count": 1}}
    path.write_text(json.dumps(record), encoding="utf-8")
    original = benchmark.snapshot(tmp_path)
    record["response"]["count"] = 2
    path.write_text(json.dumps(record), encoding="utf-8")
    changed = benchmark.snapshot(tmp_path)
    assert original["sha256"] != changed["sha256"]
    assert original["files"][0]["response_sha256"] != changed["files"][0]["response_sha256"]


def test_common_payload_check_compares_content_not_cache_path():
    a, b = trial("baseline"), trial("multisource")
    assert benchmark.compare_responses(a, b)["all_common_responses_identical"]
    b["responses"][0]["response_sha256"] = "changed"
    comparison = benchmark.compare_responses(a, b)
    assert comparison["common_successful_operations"] == 1
    assert not comparison["all_common_responses_identical"]
    assert comparison["mismatches"] == [{"operation": "same-query", "target": "doi:x"}]


def test_summary_excludes_warmup_and_counts_actual_cache_reads():
    rows = [trial(strategy, block) for block in range(1, 7) for strategy in benchmark.STRATEGIES]
    warmup = trial("baseline")
    warmup.update(phase="warmup", process_wall_seconds=1000)
    summary = benchmark.summarize([warmup, *rows])
    assert summary["strategies"]["baseline"]["process_wall_seconds"]["median"] == 2
    assert summary["strategies"]["baseline"]["process_wall_seconds"]["n"] == 6
    assert summary["increments"][0]["additional_confirmed_per_additional_successful_cache_read"] is None


@pytest.mark.parametrize("changed_field", ["semantic_sha256", "responses", "counts"])
def test_summary_rejects_nondeterministic_outputs(changed_field):
    rows = [trial(strategy, block) for block in range(1, 7) for strategy in benchmark.STRATEGIES]
    rows[-1][changed_field] = {"changed": True}
    with pytest.raises(ValueError, match="changed"):
        benchmark.summarize(rows)


def test_existing_output_rejected_before_running_trials(tmp_path):
    with pytest.raises(ValueError, match="overwrite"):
        benchmark.run(tmp_path / "config", tmp_path / "cache", tmp_path, tmp_path / "work")
