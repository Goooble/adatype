import unittest

from benchmark import false_correction_counts, grouped_confidence, timing_sensitivity
from simulator import profiles


class BenchmarkTests(unittest.TestCase):
    def test_false_changes_count_correct_words_after_an_omission(self):
        self.assertEqual(false_correction_counts("one two three four", "one three fuor", "one tree four"), (1, 2))

    def test_bootstrap_uses_group_averages(self):
        summary = grouped_confidence({"first": [-.06, -.02], "second": [.02]})
        self.assertAlmostEqual(summary["mean_paired_cer_delta"], -.01)
        self.assertEqual(summary["groups"], 2)

    def test_timing_sensitivity_keeps_errors_fixed(self):
        def source(latency):
            return {"distributions": {"hold_ms": {"median": 100}, "latency_ms": {"median": latency}}}

        result = timing_sensitivity({"fast": source(120), "slow": source(400)},
                                    profiles(9, 2), ("a robin landed near the garden gate",))
        self.assertEqual(result["fast"]["cer"], result["slow"]["cer"])
        self.assertGreater(result["fast"]["effective_wpm"], result["slow"]["effective_wpm"])
