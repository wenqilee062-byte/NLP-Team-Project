"""Version-specific chronology must preserve uncertainty and provenance."""

import copy
import json
import unittest

from scholar_a.chronology import compare_intervals, source_date_interval


def interval(value, *, version="formal_publication", source="https://example.org/metadata"):
    return source_date_interval(value, version=version, source=source)


class ChronologyTests(unittest.TestCase):
    def test_picard_after_lgesql_formal_publication_months(self):
        citing = interval("2021-11", source="https://aclanthology.org/2021.emnlp-main.779/")
        target = interval("2021-08", source="https://aclanthology.org/2021.acl-long.198/")
        result = compare_intervals(citing, target)
        self.assertEqual(result["status"], "later")
        self.assertEqual(result["citing_interval"]["value"], "2021-11")
        self.assertEqual(result["citing_interval"]["precision"], "month")
        self.assertEqual(result["citing_interval"]["end"], "2021-11-30")
        self.assertEqual(result["sources"][1]["url"], target["source"])
        self.assertIn("not inferred publication days", result["basis"])

    def test_picard_after_lgesql_arxiv_first_submission_days(self):
        citing = interval("2021-09-10", version="arxiv_v1_submission", source="https://arxiv.org/abs/2109.05093")
        target = interval("2021-06-02", version="arxiv_v1_submission", source="https://arxiv.org/abs/2106.01093")
        result = compare_intervals(citing, target)
        self.assertEqual(result["status"], "later")
        self.assertEqual(result["citing_interval"]["precision"], "day")
        self.assertEqual(result["citing_interval"]["start"], result["citing_interval"]["end"])
        self.assertIn("arxiv_v1_submission", result["basis"])

    def test_earlier_and_cross_version_labels_do_not_rewrite_metadata(self):
        citing = interval("2019-11-14", version="arxiv_v1_submission")
        target = interval("2020", version="formal_publication")
        before = copy.deepcopy((citing, target))
        result = compare_intervals(citing, target)
        self.assertEqual(result["status"], "earlier")
        self.assertIn("Citing version: arxiv_v1_submission; target version: formal_publication", result["basis"])
        self.assertEqual((citing, target), before)
        result["target_interval"]["value"] = "altered"
        self.assertEqual(target["value"], "2020")

    def test_same_year_month_overlaps_whole_year(self):
        result = compare_intervals(interval("2021-11"), interval("2021"))
        self.assertEqual(result["status"], "overlap")
        self.assertEqual(result["target_interval"]["precision"], "year")

    def test_shared_boundary_or_equal_day_is_overlap(self):
        for citing, target in (("2021-11-01", "2021-11"), ("2021-11-30", "2021-11"), ("2021-11-01", "2021-11-01")):
            with self.subTest(citing=citing, target=target):
                self.assertEqual(compare_intervals(interval(citing), interval(target))["status"], "overlap")

    def test_leap_month_and_year_boundaries(self):
        self.assertEqual(interval("2020-02")["end"], "2020-02-29")
        self.assertEqual(interval("2021-02")["end"], "2021-02-28")
        self.assertEqual(compare_intervals(interval("2022"), interval("2021"))["status"], "later")

    def test_missing_date_is_unknown_and_keeps_known_source(self):
        result = compare_intervals(interval(None, version="arxiv_v1_submission"), interval("2020"))
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["citing_interval"]["precision"], "unknown")
        self.assertEqual(result["sources"][0]["version"], "arxiv_v1_submission")
        self.assertEqual(compare_intervals(None, interval("2020"))["status"], "unknown")
        self.assertEqual(compare_intervals(None, None)["sources"], [])

    def test_invalid_dates_are_not_silently_repaired(self):
        for value in ("2021-02-29", "2021-13", "0000", "2021-2", " 2021", "2021-11-01T01:02:03Z", "", 2021):
            with self.subTest(value=value), self.assertRaises(ValueError):
                interval(value)

    def test_precision_cannot_fabricate_a_day(self):
        for value, precision in (("2021-11", "day"), ("2021-11-01", "month"), (None, "day")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                source_date_interval(value, precision=precision, source="https://example.org", version="formal")

    def test_provenance_and_version_are_required(self):
        for source, version in (("", "formal"), ("https://example.org", "")):
            with self.subTest(source=source, version=version), self.assertRaises(ValueError):
                source_date_interval("2021", source=source, version=version)

    def test_inconsistent_or_incomplete_bounds_are_rejected(self):
        corrupted = interval("2021-11")
        corrupted["start"] = "2021-12-01"
        with self.assertRaises(ValueError):
            compare_intervals(corrupted, interval("2021-08"))
        with self.assertRaises(ValueError):
            compare_intervals({"start": "2021-11-01", "end": "2021-11-30"}, None)

    def test_output_is_json_ready_and_does_not_claim_semantic_verification(self):
        result = compare_intervals(interval("2022"), interval("2021"))
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertIn("does not verify a citation edge or its sentiment", result["basis"])


if __name__ == "__main__":
    unittest.main()
