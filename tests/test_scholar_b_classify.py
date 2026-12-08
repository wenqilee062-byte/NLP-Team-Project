"""Deterministic citation-intent classification behaviors."""

import unittest

from scholar_b.classify import Classification, classify_context, signal_table


class ClassifyTests(unittest.TestCase):
    def test_direct_adoption_yields_method_use(self):
        result = classify_context("We adopt LGESQL and PICARD as the backbone of our parser.")
        self.assertIsNone(result.unknown_reason)
        self.assertIn("method_use", result.labels)

    def test_extension_yields_method_extension(self):
        result = classify_context("We extend LGESQL to the context-dependent setting.")
        self.assertIn("method_extension", result.labels)
        self.assertNotIn("positive_appraisal", result.labels)

    def test_positive_appraisal_is_detected(self):
        result = classify_context("Given its superior performance, we build on StateNet.")
        self.assertIn("positive_appraisal", result.labels)

    def test_background_mention_is_background_not_positive(self):
        result = classify_context("This survey reviews recent text-to-SQL parsing methods.")
        self.assertEqual(result.labels, ["background"])

    def test_limitation_and_baseline_are_real_labels_not_positive(self):
        result = classify_context("Compared to our system, LGESQL suffers from weaker generalization.")
        self.assertIn("limitation", result.labels)
        self.assertIn("baseline_comparison", result.labels)
        self.assertNotIn("positive_appraisal", result.labels)

    def test_no_signal_returns_unknown_not_empty_or_negative(self):
        result = classify_context("See Section 3 for the definition of the metric.")
        self.assertIsNone(result.labels)
        self.assertTrue(result.unknown_reason)

    def test_failed_and_unknown_states_are_never_positive(self):
        empty = classify_context("   ")
        self.assertIsNone(empty.labels)
        self.assertTrue(empty.unknown_reason)

    def test_signal_table_includes_all_agreed_labels(self):
        table = signal_table()
        self.assertEqual(set(table), {
            "positive_appraisal", "method_use", "method_extension", "resource_reuse",
            "background", "limitation", "baseline_comparison",
        })


if __name__ == "__main__":
    unittest.main()
