"""Safety boundaries for a disposable reproduction; no installations/network."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest


SPEC = importlib.util.spec_from_file_location("clean_environment", Path(__file__).resolve().parents[1] / "scripts/verify_clean_environment.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


@pytest.mark.parametrize("name", ["../.env", "/etc/passwd", "C:/secret", "src/file:stream", "src\\file.py", ".env", ".env.production", ".cache/http/x", ".venv/x", "runs/x", "data/../.env"])
def test_private_or_escaping_snapshot_path_is_rejected(name):
    with pytest.raises(ValueError):
        MODULE.safe_relative(name)


def test_public_cache_and_empty_env_example_are_permitted():
    assert MODULE.safe_relative("data/http-cache-round2/test.json").as_posix() == "data/http-cache-round2/test.json"
    assert MODULE.safe_relative(".env.example").name == ".env.example"


def test_overlay_is_individual_explicit_public_paths(tmp_path):
    manifest = tmp_path / "files.json"
    manifest.write_text(json.dumps(["src/a.py", "tests/a.py"]), encoding="utf-8")
    assert MODULE.overlay_paths(manifest) == ["src/a.py", "tests/a.py"]
    manifest.write_text(json.dumps(["secrets.txt"]), encoding="utf-8")
    with pytest.raises(ValueError, match="public"):
        MODULE.overlay_paths(manifest)
    manifest.write_text(json.dumps(["src/a.py", "src/a.py"]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        MODULE.overlay_paths(manifest)


def test_environment_does_not_inherit_credentials_proxy_or_python_path(tmp_path, monkeypatch):
    for name in ("OPENALEX_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "SCHOLAR_HTTP_PROXY", "HTTPS_PROXY", "PIP_INDEX_URL", "PYTHONPATH", "UV_INDEX_URL", "VIRTUAL_ENV"):
        monkeypatch.setenv(name, "sensitive-test-value")
    env = MODULE.clean_environment(tmp_path)
    assert "sensitive-test-value" not in env.values()
    assert "OPENALEX_API_KEY" not in env
    assert "HTTPS_PROXY" not in env
    assert env["HOME"] == str(tmp_path / "isolated-home")
    install = MODULE.clean_environment(tmp_path, proxy="http://127.0.0.1:7890")
    assert install["HTTPS_PROXY"] == "http://127.0.0.1:7890"
    with pytest.raises(ValueError, match="without credentials"):
        MODULE.clean_environment(tmp_path, proxy="http://user:password@proxy.example/")


def test_archive_excludes_private_paths_and_rejects_symlinks(tmp_path):
    archive = tmp_path / "base.tar"
    with tarfile.open(archive, "w") as output:
        for name, value in [(".env", b"private"), (".cache/x", b"private"), ("data/public.json", b"{}")]:
            entry = tarfile.TarInfo(name)
            entry.size = len(value)
            output.addfile(entry, io.BytesIO(value))
    assert MODULE.extract_snapshot(archive, tmp_path / "source") == ["data/public.json"]
    assert not (tmp_path / "source/.env").exists()
    with tarfile.open(archive, "w") as output:
        entry = tarfile.TarInfo("src/leak")
        entry.type = tarfile.SYMTYPE
        entry.linkname = "../../.env"
        output.addfile(entry)
    with pytest.raises(ValueError, match="symlinks"):
        MODULE.extract_snapshot(archive, tmp_path / "source2")


def test_existing_output_is_refused_before_any_subprocess(tmp_path, monkeypatch):
    repo = tmp_path / "repository"
    output = repo / "runs/existing"
    output.mkdir(parents=True)
    monkeypatch.setattr(MODULE.subprocess, "run", lambda *a, **k: pytest.fail("Must not start subprocess"))
    args = MODULE.argparse.Namespace(repo=repo, output=output, overlay_list=None)
    with pytest.raises(FileExistsError):
        MODULE.reproduce(args)


def test_offline_script_runner_preserves_sibling_imports_and_blocks_sockets(tmp_path):
    runner = tmp_path / "offline_entry.py"
    runner.write_text(MODULE.OFFLINE_RUNNER, encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "local_helper.py").write_text("VALUE = 'local-import-ok'\n", encoding="utf-8")
    script = scripts / "example.py"
    script.write_text("import socket\nfrom local_helper import VALUE\nprint(VALUE)\nsocket.create_connection(('example.org', 443))\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(runner), "script", str(script)], cwd=tmp_path,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0
    assert "local-import-ok" in result.stdout
    assert "forbids network sockets" in result.stderr
    assert "ModuleNotFoundError" not in result.stderr


def reproduction_args(tmp_path, **overrides):
    values = dict(repo=tmp_path, output=tmp_path / "runs/new", overlay_list=None, full_tests=False,
                  install_proxy=None, ref="test-ref")
    values.update(overrides)
    return MODULE.argparse.Namespace(**values)


def test_invalid_proxy_records_failed_instead_of_stale_running(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE.subprocess, "run", lambda *a, **k: pytest.fail("No command should run"))
    args = reproduction_args(tmp_path, install_proxy="invalid://proxy")
    with pytest.raises(ValueError, match="Installation proxy"):
        MODULE.reproduce(args)
    report = json.loads((args.output / "acceptance_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["failure"]["type"] == "ValueError"
    assert report["finished_at"]


def test_environment_initialization_failure_is_recorded(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError("synthetic environment initialization denial")
    monkeypatch.setattr(MODULE, "clean_environment", denied)
    args = reproduction_args(tmp_path)
    with pytest.raises(PermissionError):
        MODULE.reproduce(args)
    report = json.loads((args.output / "acceptance_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["failure"]["type"] == "PermissionError"
    assert report["finished_at"]


@pytest.mark.parametrize("interruption", [False, True])
def test_aborted_command_is_recorded_with_partial_timeout_output(tmp_path, monkeypatch, interruption):
    def aborted(*args, **kwargs):
        if interruption:
            raise KeyboardInterrupt()
        raise subprocess.TimeoutExpired(args[0], 900, output=b"partial stdout\xff", stderr=b"partial stderr")
    monkeypatch.setattr(MODULE.subprocess, "run", aborted)
    args = reproduction_args(tmp_path)
    with pytest.raises(KeyboardInterrupt if interruption else subprocess.TimeoutExpired):
        MODULE.reproduce(args)
    report = json.loads((args.output / "acceptance_report.json").read_text(encoding="utf-8"))
    assert report["status"] == ("interrupted" if interruption else "failed")
    assert report["finished_at"]
    event = report["commands"][0]
    assert event["label"] == "git-ref"
    assert event["exit_code"] is None and event["partial_output_only"] is True
    assert event["execution_error"] == ("KeyboardInterrupt" if interruption else "TimeoutExpired")
    if not interruption:
        assert "partial stdout" in (args.output / "logs/git-ref.stdout.txt").read_text(encoding="utf-8")
        assert (args.output / "logs/git-ref.stderr.txt").read_text(encoding="utf-8") == "partial stderr"
