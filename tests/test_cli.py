"""CLI contract, environment and cross-file validation checks without network."""

import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scholar_a import cli


CONFIG = '''name = "Lu Chen"
institution = "Shanghai Jiao Tong University"
homepage = "https://example.org/chen"
scholar_id = "scholar-id"
cutoff_date = "2026-12-05"
representative_limit = 3
candidate_limit = 20
deep_read_limit = 10
max_requests = 80
max_seconds = 600
max_author_pages = 30
network_retries = 3
[[anchors]]
doi = "10.18653/v1/2021.acl-long.198"
title = "LGESQL"
url = "https://aclanthology.org/2021.acl-long.198/"
contribution = "Text-to-SQL"
aliases = ["LGESQL"]
'''


def core_payloads():
    return {
        "scholar": {"author_id": "a", "name": "Lu Chen", "institution": "SJTU", "homepage": "https://example.org/chen", "identity_status": "needs_review"},
        "representative_papers": [{"paper_id": "target", "title": "Target"}],
        "citing_papers": {"target": [{"paper_id": "citing", "title": "Citing", "citing_id": "citing", "target_paper_id": "target", "relation_status": "database_confirmed", "candidate_selected": True, "selected_for_deep_read": True}]},
        "manifest": {"status": "partial", "representatives": 1, "candidate_selected": 1, "selected_for_deep_read": 1, "identity_status": "needs_review"},
    }


def write_run(directory: Path, payloads=None):
    directory.mkdir(parents=True, exist_ok=True)
    payloads = core_payloads() if payloads is None else payloads
    for name, data in payloads.items():
        envelope = {"schema_version": "0.1", "run_id": "test-run", "created_at": "2026-12-05T00:00:00Z", "data": data}
        (directory / f"{name}.json").write_text(json.dumps(envelope), encoding="utf-8")


class EnvironmentTests(unittest.TestCase):
    def test_literal_loading_and_process_environment_precedence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("# comment\nexport OPENALEX_API_KEY='file-key'\nS2_API_KEY=abc#fragment\nEXPRESSION=\"$(echo never-run) ${HOME}\" # comment\nEMPTY=\nNAME=content # trailing comment\nQUOTED='value' # 'comment with quotes'\n", encoding="utf-8")
            values = {"OPENALEX_API_KEY": "process-key"}
            loaded = cli.load_env_file(path, values)
            self.assertEqual(values["OPENALEX_API_KEY"], "process-key")
            self.assertNotIn("OPENALEX_API_KEY", loaded)
            self.assertEqual(values["S2_API_KEY"], "abc#fragment")
            self.assertEqual(values["EXPRESSION"], "$(echo never-run) ${HOME}")
            self.assertEqual(values["EMPTY"], "")
            self.assertEqual(values["NAME"], "content")
            self.assertEqual(values["QUOTED"], "value")

    def test_invalid_env_is_atomic_and_diagnostic_omits_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("GOOD=secret-value\nBAD='private-unclosed\n", encoding="utf-8")
            values = {}
            with self.assertRaises(cli.CliError) as caught:
                cli.load_env_file(path, values)
            self.assertEqual(values, {})
            self.assertNotIn("private-unclosed", str(caught.exception))
            self.assertEqual(cli.load_env_file(Path(folder) / "missing", values), [])


class ConfigTests(unittest.TestCase):
    def test_config_and_effective_budget_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(CONFIG, encoding="utf-8")
            config = cli.load_config(path, max_requests=12, max_seconds=2.5)
            self.assertEqual(config["max_requests"], 12)
            self.assertEqual(config["max_seconds"], 2.5)
            self.assertEqual(config["cutoff_date"], "2026-12-05")
            with self.assertRaises(cli.CliError):
                cli.load_config(path, max_requests=0)
            with self.assertRaises(cli.CliError):
                cli.load_config(path, max_seconds=float("inf"))

    def test_invalid_scope_and_dates_fail_before_http_client_creation(self):
        replacements = [
            ("representative_limit = 3", "representative_limit = 5"),
            ("candidate_limit = 20", "candidate_limit = 21"),
            ("deep_read_limit = 10", "deep_read_limit = 11"),
            ("candidate_limit = 20", "candidate_limit = 5"),
            ("max_requests = 80", "max_requests = true"),
            ('cutoff_date = "2026-12-05"', 'cutoff_date = "2026-02-30"'),
            ('cutoff_date = "2026-12-05"', 'cutoff_date = 2026-12-05'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            for before, after in replacements:
                with self.subTest(after=after):
                    path.write_text(CONFIG.replace(before, after), encoding="utf-8")
                    with patch.object(cli, "JsonHttpClient") as client, contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(cli.main(["run", "--config", str(path)]), 2)
                        client.assert_not_called()

    def test_four_paper_allocation_is_explicit_and_normalised(self):
        allocations = '''total_deep_read_limit = 30
representative_dois = ["10.1234/LGESQL", "10.1234/StateNet", "10.1234/Schema", "10.1234/Shadow"]
[deep_read_limits]
"10.1234/LGESQL" = 10
"10.1234/StateNet" = 10
"10.1234/Schema" = 5
"10.1234/Shadow" = 5
'''
        config_text = CONFIG.replace("representative_limit = 3", "representative_limit = 4").replace("[[anchors]]", allocations + "[[anchors]]")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(config_text, encoding="utf-8")
            result = cli.load_config(path)
            self.assertEqual(result["representative_limit"], 4)
            self.assertEqual(sum(result["deep_read_limits"].values()), 30)
            self.assertEqual(result["deep_read_limits"]["10.1234/statenet"], 10)
            self.assertEqual(result["representative_dois"][1], "10.1234/statenet")
            invalid = [
                config_text.replace('"10.1234/Schema" = 5', '"10.1234/Schema" = 6'),
                config_text.replace('"10.1234/Schema" = 5', '"10.1234/Schema" = 0'),
                config_text.replace('"10.1234/Schema" = 5', '"10.1234/Schema" = true'),
                config_text.replace('"10.1234/LGESQL" = 10', '"10.1234/LGESQL" = 11'),
                config_text.replace("total_deep_read_limit = 30", "total_deep_read_limit = 31"),
                config_text.replace("total_deep_read_limit = 30", "total_deep_read_limit = 25"),
                CONFIG.replace("representative_limit = 3", "representative_limit = 4"),
                config_text.replace(', "10.1234/Shadow"]', ']'),
                config_text.replace(', "10.1234/Shadow"]', ', "10.1234/schema"]'),
                config_text.replace('"10.1234/Shadow" = 5', '"10.1234/other" = 5'),
            ]
            for index, value in enumerate(invalid):
                with self.subTest(case=index):
                    path.write_text(value, encoding="utf-8")
                    with self.assertRaises(cli.CliError):
                        cli.load_config(path)


class SavedRunTests(unittest.TestCase):
    def test_valid_partial_run_keeps_unknown_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            write_run(directory)
            result = cli.validate_run(directory)
            self.assertTrue(result["valid"])
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["selected_for_deep_read"], 1)

    def test_invalid_reference_and_selection_relationships_are_rejected(self):
        bad_payloads = []
        values = core_payloads()
        values["citing_papers"]["target"][0]["target_paper_id"] = "another-target"
        bad_payloads.append(values)
        values = core_payloads()
        values["citing_papers"]["target"][0]["relation_status"] = "needs_verification"
        bad_payloads.append(values)
        values = core_payloads()
        values["citing_papers"]["target"][0]["candidate_selected"] = False
        bad_payloads.append(values)
        values = core_payloads()
        values["citing_papers"] = {"another-target": values["citing_papers"]["target"]}
        bad_payloads.append(values)
        values = core_payloads()
        values["citing_papers"]["target"].append(copy.deepcopy(values["citing_papers"]["target"][0]))
        bad_payloads.append(values)
        values = core_payloads()
        values["manifest"]["selected_for_deep_read"] = 0
        bad_payloads.append(values)
        with tempfile.TemporaryDirectory() as folder:
            for index, values in enumerate(bad_payloads):
                with self.subTest(case=index):
                    write_run(Path(folder), values)
                    with self.assertRaises(cli.CliError):
                        cli.validate_run(Path(folder))

    def test_run_ids_required_files_and_unknown_fields_are_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            write_run(directory)
            path = directory / "manifest.json"
            envelope = json.loads(path.read_text(encoding="utf-8"))
            envelope["run_id"] = "wrong-run"
            path.write_text(json.dumps(envelope), encoding="utf-8")
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory)
            write_run(directory)
            values = json.loads((directory / "representative_papers.json").read_text(encoding="utf-8"))
            values["data"][0]["positive_impact"] = True
            (directory / "representative_papers.json").write_text(json.dumps(values), encoding="utf-8")
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory)
            write_run(directory)
            (directory / "scholar.json").unlink()
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory)

    def test_candidate_and_deep_read_caps_are_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            values = core_payloads()
            template = values["citing_papers"]["target"][0]
            values["citing_papers"]["target"] = [{**template, "paper_id": f"p{i}", "citing_id": f"p{i}", "selected_for_deep_read": False} for i in range(21)]
            write_run(Path(folder), values)
            with self.assertRaises(cli.CliError):
                cli.validate_run(Path(folder))

    def test_four_papers_with_10_10_5_5_budget_and_per_target_enforcement(self):
        values = core_payloads()
        values["representative_papers"] = [{"paper_id": f"target-{index}", "title": f"Target {index}", "external_ids": {"doi": f"10.1234/p{index}"}} for index in range(4)]
        values["citing_papers"] = {}
        for index, limit in enumerate((10, 10, 5, 5)):
            target = f"target-{index}"
            values["citing_papers"][target] = [{"paper_id": f"p{index}-{number}", "title": "Citing", "citing_id": f"p{index}-{number}", "target_paper_id": target, "relation_status": "database_confirmed", "candidate_selected": True, "selected_for_deep_read": True} for number in range(limit)]
        values["manifest"].update(mode="full", representatives=4, candidate_selected=30, selected_for_deep_read=30,
                                  total_deep_read_limit=30, per_target_deep_read_limits={f"target-{index}": limit for index, limit in enumerate((10, 10, 5, 5))})
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            write_run(directory, values)
            self.assertEqual(cli.validate_run(directory)["selected_for_deep_read"], 30)
            # Transfer one slot between targets: global total is unchanged, but
            # the user did not authorise reallocating Schema-Guided's budget.
            invalid = copy.deepcopy(values)
            invalid["citing_papers"]["target-0"].pop()
            extra = {**invalid["citing_papers"]["target-2"][0], "paper_id": "extra", "citing_id": "extra"}
            invalid["citing_papers"]["target-2"].append(extra)
            write_run(directory, invalid)
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory)
            # Requested limits still apply when validating against a config,
            # even if an older manifest omitted the optional allocation field.
            invalid["manifest"].pop("per_target_deep_read_limits")
            write_run(directory, invalid)
            requested = {"representative_limit": 4, "candidate_limit": 20, "deep_read_limit": 10,
                         "total_deep_read_limit": 30, "deep_read_limits": {f"10.1234/p{index}": limit for index, limit in enumerate((10, 10, 5, 5))}}
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory, config=requested)
            # Standalone validation also enforces 30 globally when a legacy
            # manifest lacks the per-target allocation table.
            invalid["citing_papers"]["target-3"].append({**extra, "paper_id": "extra-2", "citing_id": "extra-2", "target_paper_id": "target-3"})
            invalid["manifest"].update(candidate_selected=31, selected_for_deep_read=31)
            write_run(directory, invalid)
            with self.assertRaises(cli.CliError):
                cli.validate_run(directory)

    def test_pilot_never_selects_more_than_five_deep_reads(self):
        values = core_payloads()
        template = values["citing_papers"]["target"][0]
        values["citing_papers"]["target"] = [{**template, "paper_id": f"p{i}", "citing_id": f"p{i}"} for i in range(6)]
        values["manifest"].update(mode="pilot", candidate_selected=6, selected_for_deep_read=6,
                                  total_deep_read_limit=30, per_target_deep_read_limits={"target": 10})
        with tempfile.TemporaryDirectory() as folder:
            write_run(Path(folder), values)
            with self.assertRaises(cli.CliError):
                cli.validate_run(Path(folder))


class CommandTests(unittest.TestCase):
    def test_run_wires_environment_overrides_cache_proxy_and_prints_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "pyproject.toml").write_text("", encoding="utf-8")
            (root / "configs").mkdir()
            config_path = root / "configs" / "test.toml"
            config_path.write_text(CONFIG, encoding="utf-8")
            (root / ".env").write_text("OPENALEX_API_KEY=file-secret\nS2_API_KEY=file-s2\n", encoding="utf-8")
            output = root / "runs" / "test"
            captured = {}

            def fake_pipeline(config, client, output_dir, *, mode, strategy):
                captured.update(config=config, client=client, output=output_dir, mode=mode, strategy=strategy)
                self.assertEqual(os.environ["OPENALEX_API_KEY"], "process-secret")
                self.assertEqual(os.environ["S2_API_KEY"], "file-s2")
                def run():
                    values = core_payloads()
                    values["manifest"]["api_key"] = "process-secret"
                    write_run(output_dir, values)
                    return values["manifest"]
                return SimpleNamespace(run=run)

            stdout = io.StringIO()
            with patch.dict(os.environ, {"OPENALEX_API_KEY": "process-secret"}, clear=True), patch.object(cli, "JsonHttpClient") as client, patch.object(cli, "Pipeline", side_effect=fake_pipeline), contextlib.redirect_stdout(stdout):
                exit_code = cli.main(["run", "--config", str(config_path), "--mode", "full", "--strategy", "multisource", "--output", str(output), "--offline", "--proxy", "http://localhost:7890", "--max-requests", "12", "--max-seconds", "2.5"])
            self.assertEqual(exit_code, 0)
            self.assertEqual(captured["mode"], "full")
            self.assertEqual(captured["strategy"], "multisource")
            self.assertEqual(captured["config"]["max_requests"], 12)
            self.assertEqual(client.call_args.kwargs["cache_dir"], root / ".cache" / "http")
            self.assertTrue(client.call_args.kwargs["offline"])
            self.assertEqual(client.call_args.kwargs["proxy"], "http://localhost:7890")
            self.assertEqual(json.loads(stdout.getvalue())["status"], "partial")
            self.assertNotIn("process-secret", stdout.getvalue())

    def test_project_proxy_environment_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_path = root / "config.toml"
            config_path.write_text(CONFIG, encoding="utf-8")
            (root / ".env").write_text("SCHOLAR_HTTP_PROXY=http://file-proxy:1234\n", encoding="utf-8")
            output = root / "run"
            def run():
                write_run(output)
                return core_payloads()["manifest"]
            with patch.dict(os.environ, {"SCHOLAR_HTTP_PROXY": "http://process-proxy:5678"}, clear=True), patch.object(cli, "JsonHttpClient") as client, patch.object(cli, "Pipeline", return_value=SimpleNamespace(run=run)), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["run", "--config", str(config_path), "--output", str(output), "--offline"]), 0)
            self.assertEqual(client.call_args.kwargs["proxy"], "http://process-proxy:5678")

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_path = root / "config.toml"
            config_path.write_text(CONFIG, encoding="utf-8")
            with patch.object(cli, "JsonHttpClient") as client, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["run", "--config", str(config_path), "--output", str(root)]), 2)
            client.assert_not_called()

    def test_help_schema_export_and_validate_commands(self):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(cli.main(["--help"]), 0)
        self.assertIn("export-schema", stdout.getvalue())
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["export-schema", "--output", str(directory / "schemas")]), 0)
            exported = list((directory / "schemas").glob("*.schema.json"))
            self.assertEqual(len(exported), 4)
            self.assertTrue(all(json.loads(path.read_text(encoding="utf-8"))["additionalProperties"] is False for path in exported))
            write_run(directory / "run")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["validate", str(directory / "run")]), 0)
            self.assertTrue(json.loads(output.getvalue())["valid"])


if __name__ == "__main__":
    unittest.main()
