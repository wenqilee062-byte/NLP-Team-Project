import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("offline_experiments", ROOT / "scripts/replay_member_a_experiments.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def bundle():
    """Public source archive, intentionally lacking .git, .env and a venv."""
    # The desktop-managed Windows tmp_path can exceed MAX_PATH after appending
    # the real 64-character cache names. A workspace-local disposable root is short.
    workspace = ROOT / "runs"
    workspace.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="replay-test-", dir=workspace) as temporary:
        root = Path(temporary).resolve()
        assert root.parent == workspace.resolve()
        inputs = module.validate_bundle(ROOT)
        for relative in inputs:
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, dest)
        yield root


def test_real_archive_replay_all_fields_without_network_or_env(bundle, tmp_path, monkeypatch):
    assert not (bundle / ".git").exists() and not (bundle / ".env").exists()
    monkeypatch.setenv("OPENALEX_API_KEY", "must-not-be-used-in-replay")
    monkeypatch.setenv("HTTPS_PROXY", "http://invalid-proxy.example:9999")
    original_read = Path.read_bytes
    original_text = Path.read_text
    def protected_read(path):
        if path.name.startswith(".env"):
            raise AssertionError("An environment file was read")
        return original_read(path)
    monkeypatch.setattr(Path, "read_bytes", protected_read)
    def protected_text(path, *args, **kwargs):
        if path.name.startswith(".env"):
            raise AssertionError("An environment file was read")
        return original_text(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", protected_text)
    result = module.replay(bundle, tmp_path / "replay")
    assert result["offline_processing"]["network_attempts"] == 0
    assert result["offline_processing"]["blocked_network_attempts"] == 0
    assert result["offline_processing"]["cache_hits"] == 44
    assert result["logical_response_replays_equal"] == 18
    assert result["live_strategy_counts"]["enhanced"]["database_confirmed"] == 169
    assert result["equal_budget_counts"]["single_source"]["database_confirmed"] == 159
    assert result["equal_budget_counts"]["multisource"]["database_confirmed"] == 158
    assert result["equal_budget_key_differences"]["selected"]["shared"] == 38
    assert result["equal_budget_key_differences"]["deep"]["shared"] == 10
    history = result["historical_live_observations"]
    assert history["total_unique_requests"] == 18 and history["currency_cost"] is None
    assert history["cost_was_remeasured"] is False
    assert {v["requests"] for v in history["equal_budget_attributed_costs"].values()} == {8}
    assert os.environ["OPENALEX_API_KEY"] == "must-not-be-used-in-replay"
    assert "must-not-be-used-in-replay" not in json.dumps(result)
    assert all(v["all_fields_and_order_equal"] for v in result["live_strategy_exact_data_checks"].values())
    assert all(v["all_fields_and_order_equal"] for v in result["equal_budget_exact_data_checks"].values())


@pytest.mark.parametrize("path", [
    module.ANCHOR,
    module.LIVE + "/cold-observation.json",
    module.LIVE + "/protocol.json",
    module.EQUAL + "/new-page-observations.json",
    module.EQUAL + "/protocol.json",
    module.EQUAL + "/report.json",
    module.SOURCE,
    module.CONFIG,
    "src/scholar_a/normalize.py",
])
def test_changed_frozen_input_rejected(bundle, path):
    with (bundle / path).open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ValueError, match="changed|differs"):
        module.validate_bundle(bundle)


def test_cache_and_its_self_report_cannot_be_rebound(bundle):
    report_path = bundle / module.LIVE / "report.json"
    report = module.read(report_path)
    filename = next(iter(report["cache_file_sha256"]))
    cache = bundle / module.LIVE / "http-cache" / filename
    with cache.open("ab") as stream:
        stream.write(b" ")
    report["cache_file_sha256"][filename] = module.sha(cache)
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="Frozen experiment input changed"):
        module.validate_bundle(bundle)


def test_missing_cache_rejected_without_creating_output(bundle, tmp_path):
    next((bundle / module.LIVE / "http-cache").glob("*.json")).unlink()
    output = tmp_path / "rejected"
    with pytest.raises(OSError):
        module.replay(bundle, output)
    assert not output.exists()


def test_cached_url_cannot_differ_from_historical_request(tmp_path):
    cold = module.read(ROOT / module.LIVE / "cold-observation.json")
    op = cold["operations"][0]
    url = next(e["url"] for e in op["events"] if e["event"] == "request")
    filename = hashlib.sha256(url.encode()).hexdigest() + ".json"
    record = module.read(ROOT / module.LIVE / "http-cache" / filename)
    record["request"]["url"] += "&page=999"
    file = tmp_path / filename
    file.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="Cached request identity differs"):
        module.validate_observation({"operations": [op], "network_attempts": 1, "cache_hits": 0},
                                    tmp_path, {filename: module.sha(file)})


def test_historical_failure_cannot_be_replayed_as_cached_success(tmp_path):
    with pytest.raises(ValueError, match="failed historical operation"):
        module.validate_observation({"operations": [{"status": "failed", "error_code": "http_429"}]}, tmp_path, {})


def test_guard_blocks_socket_dns_and_restores_environment(monkeypatch):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "temporary-test-secret")
    original_socket = socket.socket
    with module.offline_guard() as state:
        assert "SEMANTIC_SCHOLAR_API_KEY" not in os.environ
        for call in (lambda: socket.socket(), lambda: socket.getaddrinfo("example.com", 443),
                     lambda: socket.create_connection(("example.com", 443))):
            with pytest.raises(RuntimeError, match="forbidden"):
                call()
        assert state["blocked_network_attempts"] == 3
    assert socket.socket is original_socket
    assert os.environ["SEMANTIC_SCHOLAR_API_KEY"] == "temporary-test-secret"


def test_output_overwrite_rejected_before_input_reads(tmp_path):
    output = tmp_path / "existing"
    output.mkdir()
    with pytest.raises(ValueError, match="new output"):
        module.replay(tmp_path / "missing-root", output)
