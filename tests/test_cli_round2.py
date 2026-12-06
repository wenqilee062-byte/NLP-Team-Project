"""Offline checks for refinement/handoff dispatch and bounded discovery config."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scholar_a import cli


CONFIG = '''name = "Lu Chen"
institution = "Shanghai Jiao Tong University"
homepage = "https://example.org/chen"
scholar_id = "test-scholar"
cutoff_date = "2026-12-05"
representative_limit = 1
candidate_limit = 20
deep_read_limit = 5
total_deep_read_limit = 30
max_requests = 10
max_seconds = 60
max_author_pages = 1
network_retries = 0
'''

ANCHOR = '''[[anchors]]
doi = "10.18653/v1/2021.acl-long.198"
title = "LGESQL"
url = "https://aclanthology.org/2021.acl-long.198/"
contribution = "Text-to-SQL"
'''


def source_run(path, *, role="delivery"):
    """A structurally valid tiny run; export is mocked to inspect CLI dispatch."""
    path.mkdir()
    payloads = {
        "scholar": {"author_id": "scholar", "name": "Lu Chen", "institution": "SJTU",
                    "homepage": "https://example.org/chen", "identity_status": "verified"},
        "representative_papers": [{"paper_id": "target", "title": "Target"}],
        "citing_papers": {"target": [{"paper_id": "paper", "title": "Citing paper", "citing_id": "citing",
                                     "target_paper_id": "target", "relation_status": "database_confirmed",
                                     "candidate_selected": True, "selected_for_deep_read": True}]},
        "manifest": {"status": "complete", "run_role": role, "representatives": 1,
                     "candidate_selected": 1, "selected_for_deep_read": 1, "identity_status": "verified"},
    }
    for name, data in payloads.items():
        envelope = {"schema_version": "0.1", "run_id": "source-run", "created_at": "2026-12-06T00:00:00Z", "data": data}
        (path / f"{name}.json").write_text(json.dumps(envelope), encoding="utf-8")


class PagingConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "config.toml"

    def load(self, values):
        extra = "".join(f"{name} = {json.dumps(value)}\n" for name, value in values.items())
        self.path.write_text(CONFIG + extra + ANCHOR, encoding="utf-8")
        return cli.load_config(self.path)

    def test_inclusive_paging_upper_bounds_are_accepted(self):
        result = self.load({"discovery_limit": 500, "discovery_max_pages": 10, "source_page_size": 100})
        self.assertEqual(result["discovery_limit"], 500)
        self.assertEqual(result["discovery_max_pages"], 10)
        self.assertEqual(result["source_page_size"], 100)

    def test_discovery_equal_to_candidate_limit_and_paging_defaults(self):
        result = self.load({"discovery_limit": 20})
        self.assertEqual(result["discovery_limit"], result["candidate_limit"])
        self.assertLessEqual(result["discovery_max_pages"], 10)
        self.assertLessEqual(result["source_page_size"], 100)

    def test_invalid_discovery_limits_are_rejected(self):
        for limit in (19, 0, -1, 501, True, 20.5, "20"):
            with self.subTest(limit=limit), self.assertRaises(cli.CliError):
                self.load({"discovery_limit": limit})

    def test_invalid_page_count_and_size_are_rejected(self):
        for name, values in (("discovery_max_pages", (0, -1, 11, True, 2.5, "2")),
                             ("source_page_size", (0, -1, 101, True, 5.5, "5"))):
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(cli.CliError):
                    self.load({"discovery_limit": 100, name: value})

    def test_only_delivery_and_experiment_roles_are_allowed(self):
        for role in ("delivery", "experiment"):
            with self.subTest(role=role):
                self.assertEqual(self.load({"run_role": role})["run_role"], role)
        for role in ("", "experimental", "Delivery", False):
            with self.subTest(role=role), self.assertRaises(cli.CliError):
                self.load({"run_role": role})

    def test_invalid_paging_fails_before_env_or_http_setup(self):
        self.path.write_text(CONFIG + "discovery_limit = 501\n" + ANCHOR, encoding="utf-8")
        with patch.object(cli, "load_env_file") as env, patch.object(cli, "JsonHttpClient") as client, contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["refine", "--config", str(self.path), "--source", "unused-source", "--output", "unused-output"])
        self.assertEqual(code, 2)
        env.assert_not_called()
        client.assert_not_called()


class RoundTwoCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config_path = self.root / "config.toml"
        self.config_path.write_text(CONFIG + ANCHOR, encoding="utf-8")
        self.source, self.output = self.root / "source", self.root / "output"
        self.env = patch.object(cli, "load_env_file", return_value=[]).start()
        self.addCleanup(patch.stopall)
        patch.dict(cli.os.environ, {}, clear=True).start()
        self.stdout, self.stderr = io.StringIO(), io.StringIO()

    def invoke(self, argv):
        with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            return cli.main(argv)

    def test_refine_dispatches_source_output_chronology_budget_and_offline_client(self):
        chronology = self.root / "chronology.json"
        cache = self.root / "cache"
        with patch.object(cli, "JsonHttpClient") as factory, patch.object(cli, "refine_run", return_value={"status": "complete"}) as refine, \
                patch.object(cli, "Pipeline") as pipeline, patch.object(cli, "validate_run", return_value={"valid": True}) as validate:
            client = factory.return_value.__enter__.return_value
            code = self.invoke(["refine", "--config", str(self.config_path), "--source", str(self.source),
                                "--output", str(self.output), "--chronology", str(chronology), "--cache-dir", str(cache),
                                "--max-requests", "3", "--max-seconds", "12.5", "--offline"])
        self.assertEqual(code, 0, self.stderr.getvalue())
        pipeline.assert_not_called()
        refine.assert_called_once()
        source, output, config, received_client, received_chronology = refine.call_args.args
        self.assertEqual((source, output, received_client, received_chronology), (self.source, self.output, client, chronology))
        self.assertEqual(config["max_requests"], 3)
        self.assertEqual(config["max_seconds"], 12.5)
        self.assertEqual(factory.call_args.kwargs["cache_dir"], cache)
        self.assertTrue(factory.call_args.kwargs["offline"])
        self.assertEqual(validate.call_args_list[0].args, (self.source,))
        self.assertEqual(validate.call_args_list[1].args, (self.output,))
        self.assertEqual(validate.call_args_list[1].kwargs["config"], config)
        self.env.assert_called_once()

    def test_blank_scholar_proxy_is_none_for_run_and_refine(self):
        for command in ("run", "refine"):
            with self.subTest(command=command), patch.dict(cli.os.environ, {"SCHOLAR_HTTP_PROXY": ""}), \
                    patch.object(cli, "JsonHttpClient") as factory, patch.object(cli, "refine_run", return_value={"status": "complete"}), \
                    patch.object(cli, "Pipeline") as pipeline, patch.object(cli, "validate_run", return_value={"valid": True}):
                pipeline.return_value.run.return_value = {"status": "complete"}
                argv = [command, "--config", str(self.config_path), "--output", str(self.output), "--offline"]
                if command == "refine":
                    argv.extend(["--source", str(self.source)])
                self.assertEqual(self.invoke(argv), 0, self.stderr.getvalue())
                self.assertIsNone(factory.call_args.kwargs["proxy"])

    def test_handoff_dispatches_without_constructing_network_client_or_loading_env(self):
        with patch.object(cli, "validate_run", return_value={"valid": True, "run_role": "delivery"}) as validate, \
                patch.object(cli, "export_handoff", return_value={"reading_relations": 30}) as export, \
                patch.object(cli, "JsonHttpClient") as client:
            code = self.invoke(["handoff", "--source", str(self.source), "--output", str(self.output)])
        self.assertEqual(code, 0, self.stderr.getvalue())
        validate.assert_called_once_with(self.source)
        export.assert_called_once_with(self.source, self.output)
        client.assert_not_called()
        self.env.assert_not_called()
        self.assertEqual(json.loads(self.stdout.getvalue())["reading_relations"], 30)

    def test_actual_validation_preserves_run_role_for_delivery_policy(self):
        source_run(self.source, role="experiment")
        self.assertEqual(cli.validate_run(self.source).get("run_role"), "experiment")

    def test_experiment_is_rejected_before_handoff_export(self):
        source_run(self.source, role="experiment")
        with patch.object(cli, "export_handoff", return_value={}) as export, patch.object(cli, "JsonHttpClient") as client:
            code = self.invoke(["handoff", "--source", str(self.source), "--output", str(self.output)])
        self.assertEqual(code, 2)
        export.assert_not_called()
        client.assert_not_called()
        self.env.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_refine_and_handoff_require_explicit_source_and_destination(self):
        for command in ("refine", "handoff"):
            with self.subTest(command=command), patch.object(cli, "JsonHttpClient") as client, patch.object(cli, "export_handoff") as export:
                self.assertEqual(self.invoke([command]), 2)
                client.assert_not_called()
                export.assert_not_called()
        self.env.assert_not_called()


if __name__ == "__main__":
    unittest.main()
