"""End-to-end offline checks for the B evidence agent against a synthetic handoff."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from scholar_a.consumer import read_handoff
from scholar_a.handoff import export_handoff

from scholar_b.fulltext import PdfHttpClient
from scholar_b.orchestrator import Agent, AgentConfig
from scholar_b.cli import validate_artifacts
from scholar_b.models import Envelope, Evidence, ProcessStep


DOIS = ("10.18653/v1/2021.acl-long.198", "10.18653/v1/d18-1299",
        "10.1609/aaai.v34i05.6250", "10.18653/v1/2021.naacl-main.441")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def make_handoff(root):
    source, handoff = root / "source", root / "handoff"
    source.mkdir()
    representatives = [{"paper_id": f"target:{i}", "title": f"Target {i}", "external_ids": {"doi": doi}}
                       for i, doi in enumerate(DOIS)]
    limits = {f"target:{i}": count for i, count in enumerate((10, 10, 5, 5))}
    groups = {}
    for i, (target, count) in enumerate(limits.items()):
        rows = []
        for j in range(count):
            key = "shared" if i < 2 and j == 0 else f"{i}-{j}"
            rows.append({"paper_id": f"paper:{key}", "citing_id": f"citing:{key}", "target_paper_id": target,
                         "external_ids": {"doi": f"10.5555/{key}"},
                         "title": f"Synthetic paper {key}", "abstract": None,
                         "candidate_selected": True, "selected_for_deep_read": True,
                         "relation_status": "database_confirmed", "chronological_order": "later",
                         "full_text_candidates": [f"https://example.org/{key}.pdf"],
                         "sources": [{"source": "openalex", "url": f"https://example.org/meta/{key}",
                                      "retrieved_at": "2026-12-06T00:00:00Z"}]})
        groups[target] = rows
    values = {
        "scholar": {"author_id": "scholar", "name": "Lu Chen", "institution": "SJTU",
                    "homepage": "https://example.org/chen", "identity_status": "verified"},
        "representative_papers": representatives, "citing_papers": groups,
        "manifest": {"run_role": "delivery", "status": "complete", "mode": "full", "representatives": 4,
                     "candidate_selected": 30, "selected_for_deep_read": 30, "total_deep_read_limit": 30,
                     "per_target_deep_read_limits": limits, "identity_status": "verified"},
    }
    for name, data in values.items():
        write_json(source / f"{name}.json", {"schema_version": "0.1", "run_id": "frozen-b",
                                            "created_at": "2026-12-06T00:00:00Z", "data": data})
    export_handoff(source, handoff)
    return handoff


class OfflineAgentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.handoff = make_handoff(self.root)
        self.package = read_handoff(self.handoff)
        self.cache = self.root / "cache"

    def run_agent(self, mode):
        client = PdfHttpClient(cache_dir=self.cache, offline=True, max_requests=5, max_seconds=30)
        agent = Agent(self.package, client, AgentConfig(offline=True, mode=mode))
        return agent.run(mode)

    def test_pilot_run_keeps_honest_unknown_and_not_reviewed_states(self):
        evidence, steps, summary = self.run_agent("pilot")
        self.assertEqual(len(evidence), 30)
        self.assertEqual(summary.relations_attempted, 5)
        self.assertEqual(summary.full_text_unavailable, 5)
        self.assertEqual(summary.not_reviewed, 25)
        self.assertEqual(summary.verified, 0)
        # No network in offline mode.
        self.assertEqual(summary.requests_used, 0)
        self.assertGreater(len(steps), 0)
        # The honest outcome of an offline run is a stop decision, never a label.
        self.assertTrue(any(step.action == "stop_unknown" for step in steps))
        self.assertTrue(all(step.evidence_id is None for step in steps))
        self.assertFalse(any(step.action == "classify" for step in steps))

    def test_evidence_preserves_target_and_source_ids(self):
        evidence, _, _ = self.run_agent("pilot")
        first = evidence[0]
        self.assertEqual(first.paper_id, "target:0")
        self.assertEqual(first.citing_id, "citing:shared")
        self.assertEqual(first.source_paper_id, "paper:shared")
        self.assertEqual(first.source_run_id, "frozen-b")

    def test_full_run_attempts_every_relation(self):
        _, _, summary = self.run_agent("full")
        self.assertEqual(summary.relations_attempted, 30)
        self.assertEqual(summary.not_reviewed, 0)

    def test_validate_artifacts_checks_ids_and_status(self):
        evidence, process, _ = self.run_agent("pilot")
        output = self.root / "out"
        output.mkdir()
        (output / "evidence.json").write_text(
            Envelope[list[Evidence]](run_id="frozen-b", created_at="2026-12-06T00:00:00Z", data=evidence)
            .model_dump_json(indent=2), encoding="utf-8")
        (output / "process_log.json").write_text(
            Envelope[list[ProcessStep]](run_id="frozen-b", created_at="2026-12-06T00:00:00Z", data=process)
            .model_dump_json(indent=2), encoding="utf-8")
        info = validate_artifacts(output / "evidence.json", output / "process_log.json", self.handoff)
        self.assertTrue(info["valid"])
        self.assertEqual(info["relations"], 30)
        self.assertEqual(info["unique_citing_ids"], 29)

    def test_duplicate_relation_is_rejected(self):
        evidence, process, _ = self.run_agent("pilot")
        output = self.root / "out"
        output.mkdir()
        bad = copy.deepcopy(evidence)
        bad[1] = bad[0].model_copy()
        (output / "evidence.json").write_text(
            Envelope[list[Evidence]](run_id="frozen-b", created_at="2026-12-06T00:00:00Z", data=bad)
            .model_dump_json(indent=2), encoding="utf-8")
        (output / "process_log.json").write_text(
            Envelope[list[ProcessStep]](run_id="frozen-b", created_at="2026-12-06T00:00:00Z", data=process)
            .model_dump_json(indent=2), encoding="utf-8")
        from scholar_b.cli import CliError
        with self.assertRaises(CliError):
            validate_artifacts(output / "evidence.json", output / "process_log.json", self.handoff)


if __name__ == "__main__":
    unittest.main()
