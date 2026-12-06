"""Reproduce A's local handoff in a new, isolated environment from a Git snapshot.

Only dependency installation may use the network. Acceptance commands run with a
socket guard, no inherited API credentials, and explicit exported public caches.
An optional JSON list overlays individually named current files on the Git base.
No existing run directory, source environment or system configuration is changed.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlsplit


BLOCKED_PARTS = {".git", ".venv", ".cache", "__pycache__", ".pytest_cache", "runs"}
ALLOWED_OVERLAY_ROOTS = {"src", "scripts", "tests", "configs", "data", "handoff", "evaluation", "schemas", "docs"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_relative(name: str) -> Path:
    """Reject traversal, private paths and Windows drive/ADS syntax before reading."""
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Snapshot paths must be relative POSIX paths")
    parts = PurePosixPath(name).parts
    if PurePosixPath(name).is_absolute() or any(part in {"..", "."} for part in parts):
        raise ValueError("Snapshot paths cannot traverse directories")
    if any(part.lower() in BLOCKED_PARTS or (part.lower().startswith(".env") and part != ".env.example") for part in parts):
        raise ValueError("Private/generated paths cannot enter a reproduction snapshot")
    return Path(*parts)


def overlay_paths(path: Path | None) -> list[str]:
    if path is None:
        return []
    values = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
        raise ValueError("Overlay list must be a JSON array of individual relative file paths")
    if len(values) != len(set(values)):
        raise ValueError("Overlay list contains duplicate paths")
    for name in values:
        relative = safe_relative(name)
        if relative.parts[0] not in ALLOWED_OVERLAY_ROOTS and name not in {"pyproject.toml", "requirements.lock", "README.md", ".env.example"}:
            raise ValueError("Overlay file is outside the explicit public source/data roots")
    return sorted(values)


def clean_environment(output: Path, *, proxy: str | None = None) -> dict[str, str]:
    # Read only OS launch variables, never copy arbitrary environment variables.
    names = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE")
    env = {name: os.environ[name] for name in names if name in os.environ}
    home, temporary = output / "isolated-home", output / "tmp"
    for directory in (home, temporary, home / "AppData/Local", home / "AppData/Roaming"):
        directory.mkdir(parents=True, exist_ok=True)
    env.update({"HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home / "AppData/Roaming"),
                "LOCALAPPDATA": str(home / "AppData/Local"), "TEMP": str(temporary), "TMP": str(temporary),
                "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
                "PIP_CONFIG_FILE": os.devnull, "UV_NO_CONFIG": "1", "UV_PYTHON_DOWNLOADS": "never",
                "NO_COLOR": "1"})
    if proxy:
        parsed = urlsplit(proxy)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Installation proxy must be an HTTP(S) URL without credentials, query or fragment")
        env.update({"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy})
    return env


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract_snapshot(archive: Path, destination: Path) -> list[str]:
    destination.mkdir()
    extracted = []
    with tarfile.open(archive) as source:
        for member in source:
            try:
                relative = safe_relative(member.name.rstrip("/"))
            except ValueError:
                # Tracked private/generated paths are excluded even from a future ref.
                continue
            target = destination / relative
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(member) as reader, target.open("xb") as writer:
                    shutil.copyfileobj(reader, writer)
                extracted.append(relative.as_posix())
            else:
                raise ValueError("Snapshot symlinks and non-regular entries are not supported")
    return sorted(extracted)


def queue_signature(path: Path) -> dict[str, list[tuple]]:
    groups = json.loads(path.read_text(encoding="utf-8"))["data"]
    return {target: [(row["paper_id"], row["citing_id"], row["target_paper_id"], row["relation_status"],
                       row["candidate_selected"], row["selected_for_deep_read"]) for row in rows]
            for target, rows in groups.items()}


OFFLINE_RUNNER = '''import runpy, socket, sys
from pathlib import Path
def forbidden(*args, **kwargs):
    raise AssertionError("Clean-environment acceptance forbids network sockets")
socket.socket.connect = forbidden
socket.socket.connect_ex = forbidden
socket.create_connection = forbidden
socket.getaddrinfo = forbidden
kind, target, *args = sys.argv[1:]
sys.argv = [target, *args]
if kind == "module":
    sys.path[0] = str(Path.cwd())
    runpy.run_module(target, run_name="__main__", alter_sys=True)
elif kind == "script":
    sys.path[0] = str(Path(target).resolve().parent)
    runpy.run_path(target, run_name="__main__")
else:
    raise SystemExit("Unknown guarded entry mode")
'''


def reproduce(args: argparse.Namespace) -> dict:
    repo = args.repo.resolve()
    output = args.output.resolve()
    if not output.is_relative_to((repo / "runs").resolve()) or output == repo / "runs":
        raise ValueError("Use a new child directory under this repository's runs directory")
    names = overlay_paths(args.overlay_list)
    # Validate every source before creating output; symlinks must not escape repo.
    for name in names:
        original = repo / safe_relative(name)
        if not original.is_file() or not original.resolve().is_relative_to(repo):
            raise ValueError(f"Overlay is not a regular in-repository file: {name}")
        safe_relative(original.resolve().relative_to(repo).as_posix())
    output.mkdir(parents=True, exist_ok=False)
    report = {"schema_version": "1", "started_at": datetime.now(UTC).isoformat(), "status": "running",
              "source_repository": str(repo), "output_directory": str(output), "commands": [],
              "overlay_files": [], "full_tests_requested": args.full_tests,
              "limitations": ["Runtime/test versions are pinned but requirements.lock has no artifact hashes.",
                              "Build requirements (including hatchling) are ranges, resolved in uv's isolated build environment.",
                              "API cache replay verifies saved metadata, not live services, B's reading or citation semantics."]}
    report_path = output / "acceptance_report.json"
    write_json(report_path, report)
    logs = output / "logs"

    def command(label: str, argv: list[str], *, cwd: Path = repo, install: bool = False, guarded: bool = False,
                expected_exit: int = 0) -> str:
        print(f"[{label}] running", flush=True)
        began = time.monotonic()
        failure = None
        try:
            completed = subprocess.run(argv, cwd=cwd, env=installation_env if install else env,
                                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            stdout, stderr, exit_code = completed.stdout, completed.stderr, completed.returncode
        except (OSError, subprocess.SubprocessError, KeyboardInterrupt) as error:
            failure = error
            stdout, stderr, exit_code = getattr(error, "stdout", None), getattr(error, "stderr", None), None
        # TimeoutExpired may carry bytes even when subprocess.run(text=True).
        def decoded(value):
            return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
        stdout, stderr = decoded(stdout), decoded(stderr)
        (logs / f"{label}.stdout.txt").write_text(stdout, encoding="utf-8")
        (logs / f"{label}.stderr.txt").write_text(stderr, encoding="utf-8")
        event = {"label": label, "argv": argv, "cwd": str(cwd), "exit_code": exit_code,
                 "expected_exit_code": expected_exit, "duration_seconds": round(time.monotonic() - began, 3),
                 "socket_guard": guarded, "installation_network_allowed": install}
        if failure is not None:
            event["execution_error"] = type(failure).__name__
            event["partial_output_only"] = True
        report["commands"].append(event)
        write_json(report_path, report)
        if failure is not None:
            raise failure
        if exit_code != expected_exit:
            raise RuntimeError(f"{label} failed; inspect its isolated logs (exit {exit_code})")
        print(f"[{label}] passed", flush=True)
        return stdout

    try:
        env = clean_environment(output)
        installation_env = clean_environment(output, proxy=args.install_proxy)
        logs.mkdir()
        commit = command("git-ref", ["git", "rev-parse", "--verify", f"{args.ref}^{{commit}}"], cwd=repo).strip()
        report["base_commit"] = commit
        report["snapshot_kind"] = "git_commit_plus_explicit_overlay" if names else "git_commit_snapshot"
        tree = command("git-file-list", ["git", "ls-tree", "-rz", "--name-only", commit], cwd=repo)
        for tracked in tree.split("\0"):
            if tracked:
                # Refuse such a ref before even saving an archive containing it.
                safe_relative(tracked)
        archive = output / "base-snapshot.tar"
        command("git-archive", ["git", "archive", "--format=tar", "--output", str(archive), commit], cwd=repo)
        report["archive_sha256"] = sha256(archive)
        source = output / "source"
        snapshot_files = set(extract_snapshot(archive, source))
        for name in names:
            original, target = repo / name, source / name
            before = sha256(target) if target.exists() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            contents = original.read_bytes()
            target.write_bytes(contents)
            report["overlay_files"].append({"path": name, "base_sha256": before,
                                            "overlay_sha256": hashlib.sha256(contents).hexdigest()})
            snapshot_files.add(name)
        hashes = {name: sha256(source / name) for name in sorted(snapshot_files)}
        write_json(output / "snapshot_sha256.json", hashes)
        report["snapshot_manifest_sha256"] = sha256(output / "snapshot_sha256.json")
        report["runner_sha256"] = sha256(Path(__file__).resolve())
        report["lock_sha256"] = hashes["requirements.lock"]
        report["snapshot_file_count"] = len(hashes)
        uv = str(Path(args.uv).resolve()) if Path(args.uv).is_file() else shutil.which(args.uv)
        if not uv:
            raise ValueError("Install uv separately or supply its executable path with --uv")
        common = [uv, "--no-config", "--cache-dir", str(output / "uv-cache")]
        report["uv_version"] = command("uv-version", [uv, "--version"]).strip()
        venv = output / "venv"
        command("create-venv", [*common, "venv", "--python", args.python, "--no-python-downloads", str(venv)], cwd=source)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        command("install-lock", [*common, "pip", "sync", "--python", str(python), "--default-index", "https://pypi.org/simple", "requirements.lock"], cwd=source, install=True)
        command("install-project", [*common, "pip", "install", "--verbose", "--python", str(python), "--default-index", "https://pypi.org/simple", "--no-deps", "-e", "."], cwd=source, install=True)
        report["editable_install_resolution_versions"] = dict(re.findall(
            r"Selecting: ([A-Za-z0-9_.-]+)==([^\s]+)", (logs / "install-project.stderr.txt").read_text(encoding="utf-8")))
        check_code = ("import importlib.metadata as m,json,sys,scholar_a; "
                      "print(json.dumps({'python':sys.version,'executable':sys.executable,'prefix':sys.prefix,"
                      "'base_prefix':sys.base_prefix,'module':scholar_a.__file__,"
                      "'distributions':{d.metadata['Name']:d.version for d in m.distributions()}},sort_keys=True))")
        environment = json.loads(command("verify-installation", [str(python), "-I", "-c", check_code], cwd=source))
        if Path(environment["prefix"]).resolve() != venv.resolve() or not Path(environment["module"]).resolve().is_relative_to(source):
            raise AssertionError("Acceptance imported a package outside the isolated environment/snapshot")
        if not environment["python"].startswith("3.12.7 "):
            raise AssertionError("This acceptance requires the documented Python 3.12.7 interpreter")
        normalize = lambda value: re.sub(r"[-_.]+", "-", value).lower()
        installed = {normalize(k): v for k, v in environment["distributions"].items()}
        pinned = dict(re.findall(r"^([A-Za-z0-9_.-]+)==([^\s]+)$", (source / "requirements.lock").read_text(), re.M))
        if not pinned or any(installed.get(normalize(name)) != version for name, version in pinned.items()):
            raise AssertionError("Installed dependencies do not match every locked version")
        report["environment"] = environment
        report["locked_versions_verified"] = len(pinned)
        runner = output / "offline_entry.py"
        runner.write_text(OFFLINE_RUNNER, encoding="utf-8")

        def offline(label: str, kind: str, target: str, *arguments: str, expected_exit: int = 0) -> str:
            return command(label, [str(python), str(runner), kind, target, *arguments], cwd=source, guarded=True,
                           expected_exit=expected_exit)

        handoff = "handoff/20261206-member-b"
        reading = json.loads(offline("read-handoff", "script", "scripts/read_handoff.py", "--handoff", handoff))
        template = json.loads(offline("validate-empty-template", "script", "scripts/validate_review_results.py", "--handoff", handoff,
                                      "--results", handoff + "/review_template.json"))
        if (reading["reading_relations"], reading["unique_citing_ids"], reading["pilot_relations"]) != (30, 29, 5):
            raise AssertionError("Frozen handoff relation counts changed")
        if not template["worksheet_valid"] or template["not_started_relations"] != 30 or template["check_status_counts"].get("verified", 0):
            raise AssertionError("Empty template must remain 30 unstarted and zero verified")
        if template["formal_evidence_schema_validated"]:
            raise AssertionError("A's working template is not B/C's formal evidence schema")
        report["handoff_acceptance"] = {"reading_relations": 30, "unique_citing_ids": 29, "pilot_relations": 5,
                                         "empty_template_not_started": 30, "empty_template_verified": 0}
        supplement = source / "data/20261206-enriched/metadata_supplements.json"
        if args.full_tests or supplement.exists():
            regenerated = output / "regenerated-handoff"
            offline("export-handoff", "module", "scholar_a.cli", "handoff", "--source", "data/20261206-enriched", "--output", str(regenerated))
            regenerated_summary = json.loads(offline("read-regenerated-handoff", "script", "scripts/read_handoff.py", "--handoff", str(regenerated)))
            if supplement.read_bytes() != (regenerated / "metadata_supplements.json").read_bytes():
                raise AssertionError("Handoff export changed/dropped source metadata supplements")
            for name in ("reading_queue", "pilot_queue"):
                old = json.loads((source / handoff / f"{name}.json").read_text(encoding="utf-8"))["data"]
                new = json.loads((regenerated / f"{name}.json").read_text(encoding="utf-8"))["data"]
                if old != new:
                    raise AssertionError("Regenerated handoff changed frozen reading records")
            corrections = regenerated_summary["identifier_corrections"]
            correction = next((row for row in corrections if row.get("corrected_doi") == "10.32473/flairs.36.133072"), None)
            if not correction or correction["citing_id"] != "doi:10.32473/flairs.36" or correction["locator_doi"] != "10.32473/flairs.36.133072":
                raise AssertionError("Corrected article DOI locator must preserve its historical citing ID")
            report["handoff_acceptance"]["supplement_bytes_preserved"] = True
            report["handoff_acceptance"]["corrected_doi_locator_verified"] = True
            report["handoff_acceptance"]["regenerated_reading_records_equal"] = True
        refine_output = output / "replay-enriched"
        refined = json.loads(offline("replay-refine", "module", "scholar_a.cli", "refine", "--source", "data/20261205-enhanced",
                                      "--config", "configs/chen_lu.toml", "--chronology", "configs/chronology_reviews.json",
                                      "--offline", "--cache-dir", "data/http-cache-round2", "--output", str(refine_output)))
        if refined["network_attempts"] != 0 or refined["candidate_selected"] != 80 or refined["selected_for_deep_read"] != 30:
            raise AssertionError("Offline refinement changed allocation or attempted network")
        if queue_signature(source / "data/20261205-enhanced/citing_papers.json") != queue_signature(refine_output / "citing_papers.json"):
            raise AssertionError("Refinement changed frozen relation IDs/order/status/selection")
        report["frozen_queue_signature_equal"] = True
        offline("validate-replayed-run", "module", "scholar_a.cli", "validate", str(refine_output))
        audit_output = output / "replay-prehandoff-metadata"
        audit = json.loads(offline("replay-metadata-audit", "script", "scripts/check_publication_metadata.py", "--source", "data/20261206-enriched",
                                   "--output", str(audit_output), "--cache-dir", "data/http-cache-prehandoff", "--offline"))
        expected_audit = json.loads((source / "data/20261206-prehandoff-metadata/manifest.json").read_text(encoding="utf-8"))["data"]
        for field in ("publications_checked", "publisher_status_counts", "abstract_gaps_checked", "source_abstracts_available", "queue_modified"):
            if audit[field] != expected_audit[field]:
                raise AssertionError(f"Saved metadata replay differs in {field}")
        if audit["network_attempts"] != 0:
            raise AssertionError("Offline metadata audit attempted network")
        report["offline_refine"] = refined
        report["offline_metadata_audit"] = audit
        continuation_path = source / "scripts/continue_publication_metadata.py"
        if args.full_tests or continuation_path.exists():
            continuation_output = output / "replay-metadata-continuation"
            continuation = json.loads(offline("replay-metadata-continuation", "script", "scripts/continue_publication_metadata.py",
                                              "--source", "data/20261206-enriched", "--previous", "data/20261206-prehandoff-metadata",
                                              "--output", str(continuation_output), "--cache-dir", "data/http-cache-continuation", "--offline"))
            if continuation["network_attempts"] != 0 or continuation["queue_modified"] or continuation["human_gold_added"]:
                raise AssertionError("Continuation replay must remain offline and cannot alter queues/add human gold")
            for name in ("publication_checks", "identifier_proposals", "source_snapshots"):
                expected = json.loads((source / "data/20261206-metadata-continuation" / f"{name}.json").read_text(encoding="utf-8"))["data"]
                actual = json.loads((continuation_output / f"{name}.json").read_text(encoding="utf-8"))["data"]
                if expected != actual:
                    raise AssertionError(f"Continuation replay differs in {name} data")
            report["offline_metadata_continuation"] = continuation
            report["continuation_data_equal"] = ["publication_checks", "identifier_proposals", "source_snapshots"]
        evaluation_path = source / "scripts/evaluate_member_a.py"
        if args.full_tests or evaluation_path.exists():
            evaluation_output = output / "evaluation-pending"
            reference = "evaluation/member-a-reference-v1.json"
            offline("evaluation-prepare", "script", "scripts/evaluate_member_a.py", "prepare", "--reference", reference, "--output-dir", str(evaluation_output))
            baseline_output = evaluation_output / "baseline-must-not-exist.json"
            offline("evaluation-refuses-unlocked-baseline", "script", "scripts/evaluate_member_a.py", "predict-baseline",
                    "--reference", reference, "--split-lock", str(evaluation_output / "split-lock.json"),
                    "--output", str(baseline_output), expected_exit=2)
            baseline_error = (logs / "evaluation-refuses-unlocked-baseline.stderr.txt").read_text(encoding="utf-8")
            if baseline_output.exists() or "Split lock is not finalized; baseline predictions were not generated" not in baseline_error:
                raise AssertionError("Baseline must explicitly refuse an unlocked split without writing predictions")
            report["unlocked_baseline_prediction_refused"] = True
            evaluation_args = ("--reference", reference, "--annotations", str(evaluation_output / "annotations.json"),
                               "--predictions", str(evaluation_output / "predictions.json"), "--source-root", str(source))
            state = json.loads(offline("evaluation-readiness", "script", "scripts/evaluate_member_a.py", "check", *evaluation_args))
            refused = json.loads(offline("evaluation-refuses-unlabeled-score", "script", "scripts/evaluate_member_a.py", "score",
                                         *evaluation_args, expected_exit=2))
            if state["ready"] or state["quality_metrics_computed"] or refused["quality_metrics_computed"]:
                raise AssertionError("Pending human labels must not yield quality scores")
            report["evaluation_readiness"] = state
            report["unlabeled_quality_scoring_refused"] = True
        if args.full_tests:
            suite = offline("pytest", "module", "pytest", "-q", "-p", "no:cacheprovider")
            report["test_summary"] = suite.strip().splitlines()[-1]
        if any(sha256(source / name) != digest for name, digest in hashes.items()):
            raise AssertionError("Acceptance changed a snapshotted source/data file")
        report["snapshot_files_unchanged"] = True
        report["status"] = "passed_full" if args.full_tests else "passed_basic_full_tests_pending"
    except (Exception, KeyboardInterrupt) as error:
        report["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        report["failure"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        write_json(report_path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--ref", required=True, help="Git commit/tag to archive; final commit can be checked without an overlay")
    parser.add_argument("--output", type=Path, required=True, help="New directory under repository runs/; existing paths are refused")
    parser.add_argument("--overlay-list", type=Path, help="JSON array of explicit public file paths to copy from the current workspace")
    parser.add_argument("--python", default="3.12.7", help="Python 3.12.7 executable or uv interpreter selector; downloads disabled")
    parser.add_argument("--uv", default="uv", help="uv executable; no user uv/pip configuration is loaded")
    parser.add_argument("--install-proxy", help="Optional credential-free proxy used for dependency installation only")
    parser.add_argument("--full-tests", action="store_true", help="Also run the isolated complete pytest suite after basic acceptance")
    args = parser.parse_args(argv)
    try:
        report = reproduce(args)
    except KeyboardInterrupt:
        print("acceptance interrupted; the run report preserves the interrupted state", file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError, AssertionError, subprocess.SubprocessError) as error:
        print(f"acceptance failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "report": str(args.output.resolve() / "acceptance_report.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
