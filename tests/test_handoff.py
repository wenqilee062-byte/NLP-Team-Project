"""Meaningful cross-file and reading-budget checks for the A-to-B export."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from scholar_a.handoff import HandoffError, export_handoff
from scholar_a.models import CitingPaper, Envelope, Paper, Scholar


DOIS = ["10.18653/v1/2021.acl-long.198", "10.18653/v1/d18-1299",
        "10.1609/aaai.v34i05.6250", "10.18653/v1/2021.naacl-main.441"]


def payloads():
    representatives = [
        {"paper_id": f"target:{index}/原ID", "title": title, "external_ids": {"doi": doi}}
        for index, (title, doi) in enumerate(zip(("LGESQL", "StateNet", "Schema-Guided", "ShadowGNN"), DOIS))
    ]
    limits = {paper["paper_id"]: limit for paper, limit in zip(representatives, (10, 10, 5, 5))}
    citing = {}
    for index, (target, limit) in enumerate(limits.items()):
        papers = []
        for number in range(limit + 1):
            # One real shared citing record gives two different target relations.
            paper_id = "citing:shared/原ID" if index < 2 and number == 0 else f"citing:{index}/{number}"
            papers.append({
                "paper_id": paper_id, "citing_id": paper_id, "target_paper_id": target,
                "title": f"Title {20 - number}", "relation_status": "database_confirmed",
                "chronological_order": "unknown" if number == 0 else "later",
                "candidate_selected": True, "selected_for_deep_read": number < limit,
                "full_text_candidates": [f"https://example.org/{index}/{number}.pdf"],
            })
        # An unselected entry precedes the original deep order; pilot must skip it.
        citing[target] = [papers[-1], *papers[:-1]]
    return {
        "scholar": {"author_id": "author:原ID", "name": "Lu Chen", "institution": "SJTU",
                    "homepage": "https://example.org/chen", "identity_status": "verified"},
        "representative_papers": representatives,
        "citing_papers": citing,
        "manifest": {"mode": "full", "representatives": 4, "candidate_selected": 34,
                     "selected_for_deep_read": 30, "total_deep_read_limit": 30,
                     "per_target_deep_read_limits": limits, "identity_status": "verified"},
    }


def write_run(path, values=None):
    path.mkdir(parents=True, exist_ok=True)
    values = payloads() if values is None else values
    for name, data in values.items():
        envelope = {"schema_version": "0.1", "run_id": "frozen-source", "created_at": "2026-12-05T00:00:00Z", "data": data}
        (path / f"{name}.json").write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metadata_attachment(values):
    row = next(iter(values["citing_papers"].values()))[1]
    row["external_ids"] = {"doi": "10.5555/legacy-issue"}
    return {
        "schema_version": "0.1", "run_id": "frozen-source", "created_at": "2026-12-05T02:00:00Z",
        "data": {"source_audit_run_id": "metadata-audit",
                 "abstract_supplements": [{"target_paper_id": row["target_paper_id"], "citing_id": row["citing_id"],
                                           "abstract": "Synthetic supplementary abstract", "source_version": "preprint_unspecified"}],
                 "identifier_corrections": [{"target_paper_id": row["target_paper_id"], "citing_id": row["citing_id"],
                                             "original_doi": "10.5555/legacy-issue", "corrected_doi": "10.5555/article",
                                             "source_urls": ["https://example.org/publisher"]}]},
    }


class HandoffTests(unittest.TestCase):
    def test_export_preserves_source_ids_order_and_cross_target_relations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output = root / "run", root / "handoff"
            values = payloads()
            write_run(source, values)
            originals = {path.name: path.read_bytes() for path in source.iterdir()}
            summary = export_handoff(source, output)
            self.assertEqual(summary["reading_queue_count"], 30)
            self.assertEqual(summary["pilot_queue_count"], 5)
            self.assertEqual(summary["unique_citing_papers"], 29)
            self.assertEqual({path.name for path in output.iterdir()}, set(summary["files"]))
            expected = [record for group in values["citing_papers"].values() for record in group if record["selected_for_deep_read"]]
            reading = read_json(output / "reading_queue.json")["data"]
            pilot = read_json(output / "pilot_queue.json")["data"]
            self.assertEqual(reading, expected)
            self.assertEqual(pilot, expected[:5])
            shared = [record for record in reading if record["citing_id"] == "citing:shared/原ID"]
            self.assertEqual(len(shared), 2)
            self.assertEqual(len({record["target_paper_id"] for record in shared}), 2)
            for filename in ("scholar.json", "representative_papers.json"):
                self.assertEqual(read_json(output / filename), read_json(source / filename))
            for path in output.glob("*.json"):
                envelope = Envelope[object].model_validate_json(path.read_text(encoding="utf-8"))
                self.assertEqual(envelope.run_id, summary["source_run_id"])
            Envelope[Scholar].model_validate_json((output / "scholar.json").read_text(encoding="utf-8"))
            Envelope[list[Paper]].model_validate_json((output / "representative_papers.json").read_text(encoding="utf-8"))
            Envelope[list[CitingPaper]].model_validate_json((output / "reading_queue.json").read_text(encoding="utf-8"))
            self.assertEqual(originals, {path.name: path.read_bytes() for path in source.iterdir()})

    def test_template_and_readme_do_not_imply_semantic_review(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            write_run(source)
            summary = export_handoff(source, output)
            reviews = read_json(output / "review_template.json")["data"]
            self.assertEqual(len(reviews), 30)
            for entry in reviews:
                self.assertEqual(entry["source_run_id"], "frozen-source")
                for name in ("status", "full_text_status", "chronology_status"):
                    self.assertEqual(entry[name], "not_started")
                self.assertIsNone(entry["labels"])
                self.assertEqual(entry["unknown_reason"], "Not reviewed yet")
                for name in ("evidence_id", "check_status", "include_in_main", "inclusion_reason", "relation_verified",
                             "version", "check_scope", "author_overlap", "evidence", "quote", "pdf_page", "printed_page",
                             "section", "context_summary", "url", "notes", "reviewer", "reviewed_at", "chronology_evidence"):
                    self.assertIsNone(entry[name])
                self.assertNotIn("page", entry)
                honors = entry["citer_honors_review"]
                self.assertEqual(honors["status"], "not_started")
                self.assertTrue(all(value is None for key, value in honors.items() if key != "status"))
            self.assertEqual(sum(entry["chronology_check_required"] for entry in reviews), 4)
            self.assertEqual(len(summary["chronology_check_required"]), 4)
            readme = (output / "README.md").read_text(encoding="utf-8")
            for phrase in ("不表示负向", "review_results.json", "target_paper_id, citing_id", "不额外增加", "不能等同于正文核实", "29 个论文记录 ID", "是 30 条的子集", "有 URL 不代表已下载或成功读取全文"):
                self.assertIn(phrase, readme)

    def test_worksheet_ids_remain_distinct_from_formal_evidence_target_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            values = payloads()
            original = next(iter(values["citing_papers"].values()))[1]
            original["paper_id"] = "source-citing-paper-id"
            original["citing_id"] = "source-citing-record-id"
            write_run(source, values)
            export_handoff(source, output)
            review = read_json(output / "review_template.json")["data"][0]
            self.assertEqual(review["paper_id"], "source-citing-paper-id")
            self.assertEqual(review["citing_id"], "source-citing-record-id")
            self.assertEqual(review["target_paper_id"], original["target_paper_id"])
            self.assertNotEqual(review["paper_id"], review["target_paper_id"])
            self.assertIsNone(review["evidence_id"])
            readme = (output / "README.md").read_text(encoding="utf-8")
            self.assertIn("A 原 `CitingPaper.paper_id`", readme)
            self.assertIn("目标 `paper_id` 必须取工作表的 `target_paper_id`", readme)
            self.assertIn("尚未完成正式 B `evidence.json` schema 的映射与校验", readme)

    def test_generated_instructions_keep_agreed_labels_statuses_and_page_conventions(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            write_run(source)
            export_handoff(source, output)
            readme = (output / "README.md").read_text(encoding="utf-8")
            for value in ("positive_appraisal", "method_use", "method_extension", "resource_reuse", "background",
                          "limitation", "baseline_comparison", "verified", "partial", "full_text_unavailable",
                          "parse_failed", "citation_not_located", "budget_stopped"):
                with self.subTest(value=value):
                    self.assertIn(f"`{value}`", readme)
            self.assertIn("check_status=null", readme)
            self.assertIn("labels=null", readme)
            self.assertIn("`pdf_page` 从 1 开始", readme)
            self.assertIn("`printed_page` 单独记录印刷页码", readme)
            self.assertNotIn("具体 labels 与主案例纳入规则由 B/C 联调确认", readme)

    def test_direct_export_rejects_otherwise_valid_experiment_before_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            values = payloads()
            values["manifest"]["run_role"] = "experiment"
            write_run(source, values)
            originals = {path.name: path.read_bytes() for path in source.iterdir()}
            with self.assertRaisesRegex(HandoffError, "experiment.*reading allocation"):
                export_handoff(source, output)
            self.assertFalse(output.exists())
            self.assertEqual(originals, {path.name: path.read_bytes() for path in source.iterdir()})
            # The role alone must cause rejection, not another fixture defect.
            values["manifest"]["run_role"] = "delivery"
            write_run(source, values)
            self.assertEqual(export_handoff(source, output)["reading_queue_count"], 30)

    def test_needs_review_source_is_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            values = payloads()
            values["manifest"]["status"] = "needs_review"
            write_run(source, values)
            originals = {path.name: path.read_bytes() for path in source.iterdir()}
            with self.assertRaisesRegex(HandoffError, "needs_review"):
                export_handoff(source, output)
            self.assertFalse(output.exists())
            self.assertEqual(originals, {path.name: path.read_bytes() for path in source.iterdir()})
            values["manifest"]["status"] = "complete"
            write_run(source, values)
            self.assertEqual(export_handoff(source, output)["reading_queue_count"], 30)

    def test_optional_chronology_reviews_preserve_original_envelope(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            write_run(source)
            original = {
                "schema_version": "0.1", "run_id": "frozen-source", "created_at": "2026-12-05T01:02:03Z",
                "data": [{"target_paper_id": "target:0/原ID", "citing_id": "citing:shared/原ID",
                          "applied": True, "previous_order": "same_year_order_unknown", "new_order": "later",
                          "comparisons": [{"status": "later", "basis": "Version-specific chronology only"}]}],
            }
            path = source / "chronology_reviews.json"
            path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
            original_bytes = path.read_bytes()
            summary = export_handoff(source, output)
            self.assertIn("chronology_reviews.json", summary["files"])
            self.assertEqual(read_json(output / "chronology_reviews.json"), original)
            self.assertEqual(path.read_bytes(), original_bytes)
            readme = (output / "README.md").read_text(encoding="utf-8")
            self.assertIn("[chronology_reviews.json](chronology_reviews.json)", readme)
            self.assertIn("仅支持时间先后判断，不是正文引用语义或正向评价证据", readme)

    def test_invalid_optional_chronology_reviews_fail_before_output_creation(self):
        invalid = []
        original = {"schema_version": "0.1", "run_id": "frozen-source", "created_at": "2026-12-05T01:02:03Z", "data": []}
        for field, value in (("run_id", "another-run"), ("run_id", " frozen-source "),
                             ("data", {"not": "a list"}), ("data", ["not a dictionary"]),
                             ("created_at", "2026-12-05T01:02:03")):
            invalid.append((field, {**original, field: value}))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, (field, content) in enumerate(invalid):
                with self.subTest(field=field, case=index):
                    source, output = root / f"run-{index}", root / f"out-{index}"
                    write_run(source)
                    (source / "chronology_reviews.json").write_text(json.dumps(content), encoding="utf-8")
                    with self.assertRaises(HandoffError):
                        export_handoff(source, output)
                    self.assertFalse(output.exists())

    def test_missing_optional_chronology_reviews_keeps_existing_handoff_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            write_run(source)
            summary = export_handoff(source, output)
            self.assertEqual(summary["reading_queue_count"], 30)
            self.assertNotIn("chronology_reviews.json", summary["files"])
            self.assertFalse((output / "chronology_reviews.json").exists())
            self.assertNotIn("[chronology_reviews.json]", (output / "README.md").read_text(encoding="utf-8"))

    def test_source_metadata_attachment_is_automatically_copied_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            values = payloads()
            attachment = metadata_attachment(values)
            write_run(source, values)
            # Non-default indentation and CRLF expose accidental reserialization.
            data = (json.dumps(attachment, ensure_ascii=False, indent=3) + "\n").replace("\n", "\r\n").encode("utf-8")
            (source / "metadata_supplements.json").write_bytes(data)
            before = {path.name: path.read_bytes() for path in source.iterdir()}
            summary = export_handoff(source, output)
            self.assertIn("metadata_supplements.json", summary["files"])
            self.assertEqual((output / "metadata_supplements.json").read_bytes(), data)
            self.assertEqual(read_json(output / "metadata_supplements.json"), attachment)
            expected = [row for group in values["citing_papers"].values() for row in group if row["selected_for_deep_read"]]
            self.assertEqual(read_json(output / "reading_queue.json")["data"], expected)
            self.assertEqual(before, {path.name: path.read_bytes() for path in source.iterdir()})
            readme = (output / "README.md").read_text(encoding="utf-8")
            self.assertIn("[metadata_supplements.json](metadata_supplements.json)", readme)
            self.assertIn("原 citing_id/paper_id 仍是历史关联键", readme)

    def test_invalid_metadata_attachment_rejected_before_any_output_is_created(self):
        for case in ("run", "abstract_key", "correction_key", "duplicate", "original_doi", "corrected_doi",
                     "same_doi", "source_url", "missing_audit_run", "bad_shape"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                source, output = Path(folder) / "run", Path(folder) / "handoff"
                values = payloads()
                attachment = metadata_attachment(values)
                data = attachment["data"]
                correction = data["identifier_corrections"][0]
                if case == "run":
                    attachment["run_id"] = "different-run"
                elif case == "abstract_key":
                    data["abstract_supplements"][0]["citing_id"] = "outside-queue"
                elif case == "correction_key":
                    correction["target_paper_id"] = "outside-target"
                elif case == "duplicate":
                    data["identifier_corrections"] *= 2
                elif case == "original_doi":
                    correction["original_doi"] = "10.5555/not-the-original"
                elif case == "corrected_doi":
                    correction["corrected_doi"] = "not-a-doi"
                elif case == "same_doi":
                    correction["corrected_doi"] = correction["original_doi"]
                elif case == "source_url":
                    correction["source_urls"] = ["file:///unsupported"]
                elif case == "missing_audit_run":
                    data.pop("source_audit_run_id")
                else:
                    data["abstract_supplements"] = {}
                write_run(source, values)
                (source / "metadata_supplements.json").write_text(json.dumps(attachment), encoding="utf-8")
                with self.assertRaises(HandoffError):
                    export_handoff(source, output)
                self.assertFalse(output.exists())

    def test_invalid_relations_and_incomplete_or_excess_budgets_fail_before_writing(self):
        invalid = []
        for field, value in (("relation_status", "needs_verification"), ("candidate_selected", False),
                             ("target_paper_id", "wrong-target"), ("citing_id", " padded-id ")):
            data = payloads()
            next(iter(data["citing_papers"].values()))[1][field] = value
            invalid.append(data)
        data = payloads()
        next(iter(data["citing_papers"].values()))[1]["selected_for_deep_read"] = False
        invalid.append(data)
        data = payloads()
        groups = list(data["citing_papers"].values())
        groups[0][1]["selected_for_deep_read"] = False
        groups[2][0]["selected_for_deep_read"] = True  # Same total, forbidden transfer.
        invalid.append(data)
        data = payloads()
        group = next(iter(data["citing_papers"].values()))
        group.append(copy.deepcopy(group[1]))
        invalid.append(data)
        data = payloads()
        data["representative_papers"][1]["paper_id"] = data["representative_papers"][0]["paper_id"]
        invalid.append(data)
        data = payloads()
        data["representative_papers"][0]["external_ids"]["doi"] = "10.1234/not-lgesql"
        invalid.append(data)
        data = payloads()
        data["citing_papers"]["unrecognised-target"] = []
        invalid.append(data)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, values in enumerate(invalid):
                with self.subTest(case=index):
                    source, output = root / f"run-{index}", root / f"out-{index}"
                    write_run(source, values)
                    with self.assertRaises(HandoffError):
                        export_handoff(source, output)
                    self.assertFalse(output.exists())

    def test_manifest_limits_and_counts_are_required_and_checked(self):
        invalid = []
        for field, value in (("total_deep_read_limit", 31), ("total_deep_read_limit", True),
                             ("selected_for_deep_read", 29), ("identity_status", "needs_review"),
                             ("candidate_limit", 21), ("per_target_deep_read_limits", None)):
            values = payloads()
            values["manifest"][field] = value
            invalid.append(values)
        for replacement in ((10, 10, 6, 4), (10, 10, True, 5), (5, 10, 10, 5), (10, 5, 10, 5)):
            values = payloads()
            values["manifest"]["per_target_deep_read_limits"] = dict(zip(values["citing_papers"], replacement))
            invalid.append(values)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, values in enumerate(invalid):
                with self.subTest(case=index):
                    source, output = root / f"run-{index}", root / f"out-{index}"
                    write_run(source, values)
                    with self.assertRaises(HandoffError):
                        export_handoff(source, output)
                    self.assertFalse(output.exists())

    def test_chronology_warnings_leave_semantic_results_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "run", Path(folder) / "handoff"
            values = payloads()
            group = next(iter(values["citing_papers"].values()))
            group[2]["chronological_order"] = "same_year_order_unknown"
            group[3]["chronological_order"] = "earlier"
            write_run(source, values)
            summary = export_handoff(source, output)
            self.assertEqual(len(summary["chronology_check_required"]), 6)
            rows = read_json(output / "review_template.json")["data"]
            for row in rows:
                self.assertIsNone(row["include_in_main"])
                self.assertIsNone(row["relation_verified"])
                self.assertIsNone(row["labels"])
                self.assertIsNone(row["check_status"])

    def test_core_schema_run_ids_and_required_files_are_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output = root / "run", root / "handoff"
            for case in ("run_id", "timestamp", "unknown_field", "missing", "invalid_json"):
                with self.subTest(case=case):
                    write_run(source)
                    path = source / "scholar.json"
                    envelope = read_json(path)
                    if case == "run_id":
                        envelope["run_id"] = "different-run"
                    elif case == "timestamp":
                        envelope["created_at"] = "2026-12-05T00:00:00"
                    elif case == "unknown_field":
                        envelope["data"]["famous"] = True
                    if case == "missing":
                        path.unlink()
                    elif case == "invalid_json":
                        path.write_text("{bad json", encoding="utf-8")
                    else:
                        path.write_text(json.dumps(envelope), encoding="utf-8")
                    with self.assertRaises(HandoffError):
                        export_handoff(source, output)
                    self.assertFalse(output.exists())

    def test_existing_destination_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output = root / "run", root / "handoff"
            write_run(source)
            output.mkdir()
            marker = output / "existing.txt"
            marker.write_text("keep", encoding="utf-8")
            with self.assertRaises(HandoffError):
                export_handoff(source, output)
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
            self.assertEqual(list(output.iterdir()), [marker])


if __name__ == "__main__":
    unittest.main()
