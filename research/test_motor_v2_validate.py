import json
import unittest

from motor_v2_validate import assess_bursts, burst_counts, summarize, validate


class FidelityTests(unittest.TestCase):
    def test_active_speed_excludes_long_gaps_and_retains_two_second_boundary(self):
        metrics, _ = summarize([{
            "person": "a", "target": "abcd", "typed": "abcd",
            "strokes": [["a", 0, 40], ["b", 100, 150], ["c", 2201, 2241], ["d", 4201, 4251]],
        }])
        self.assertAlmostEqual(metrics["wpm"]["a"][0], 48_000 / 4_251)
        self.assertAlmostEqual(metrics["active_wpm"]["a"][0], 48_000 / 2_100)

    def test_signed_flight_and_release_gap_use_different_events(self):
        metrics, counts = summarize([{
            "person": "a", "target": "abb", "typed": "abb",
            "strokes": [["a", 0, 90], ["b", 80, 120], ["b", 125, 155]],
        }])
        self.assertEqual(metrics["inter_key_ms"]["a"], [80, 45])
        self.assertEqual(metrics["flight_ms"]["a"], [-10, 5])
        self.assertEqual(metrics["same_key_release_to_press_ms"]["a"], [5])
        self.assertEqual(counts["candidate_printable_holds"], 3)

    def test_missing_pair_and_backspace_prevent_false_transitions(self):
        metrics, counts = summarize([{
            "person": "a", "target": "aaa", "typed": "aaa",
            "strokes": [["a", 0, 90], ["a", 100, None], ["a", 200, 250],
                        ["Backspace", 260, 290], ["a", 300, 350]],
        }])
        self.assertNotIn("inter_key_ms", metrics)
        self.assertNotIn("same_key_release_to_press_ms", metrics)
        self.assertEqual(counts["excluded_printable_holds"], 1)
        self.assertEqual(metrics["backspaces_per_100_chars"]["a"], [100 / 3])

    def test_optional_final_period_and_ambiguous_duplicate(self):
        metrics, counts = summarize([{
            "person": "a", "target": "Case.", "typed": "case",
            "first_text": "caase",
        }])
        self.assertEqual(metrics["final_cer_pct"]["a"], [0])
        self.assertEqual(metrics["first_candidate_duplicate_per_100_chars"]["a"], [25])
        self.assertEqual(counts["first_pass_ambiguous"], 1)
        self.assertNotIn("first_duplicate_per_100_chars", metrics)

    def test_bootstrap_identifies_a_shift_with_no_shared_sample_value(self):
        def cohort(prefix, count, center):
            return [
                {"person": f"{prefix}-{i}", "metric_samples": {"hold_ms": [center + i % 2]}}
                for i in range(count)
            ]
        observed = cohort("test", 8, 60)
        development = cohort("dev", 16, 60)
        expected = cohort("sim", 8, 60)
        shifted = cohort("sim", 8, 260)
        close = validate(observed, expected, development, reps=64)
        self.assertEqual(close["metrics"]["hold_ms"]["status"], "within_development_envelope")
        bad = validate(observed, shifted, development, reps=64)
        self.assertEqual(bad["metrics"]["hold_ms"]["status"], "outside_development_envelope")
        self.assertGreater(bad["metrics"]["hold_ms"]["wasserstein_approx"], 150)
        self.assertEqual(bad, validate(observed, shifted, development, reps=64))
        json.dumps(bad, allow_nan=False)

    def test_external_timing_banks_never_supply_label_metrics(self):
        real = [{"person": "a", "target": "ab", "typed": "ab", "strokes": [["a", 0, 10], ["b", 30, 50]]}]
        external = [{"person": "e", "timing_blocks": [[(20, 45), (30, 50)]]}]
        results = validate(real, real, [], external={"mendeley": external}, reps=5)
        self.assertEqual(results["metrics"]["hold_ms"]["external"]["mendeley"]["samples"], 2)
        self.assertNotIn("mendeley", results["metrics"]["final_cer_pct"]["external"])
        self.assertEqual(results["metrics"]["hold_ms"]["status"], "insufficient_participants")

    def test_burst_count_uses_edit_spans_and_one_clean_position(self):
        edits = [{"start": 0, "stop": 1}, {"start": 2, "stop": 4},
                 {"start": 6, "stop": 6}, {"start": 7, "stop": 8}]
        self.assertEqual(burst_counts(edits), (2, 4))
        report = assess_bursts([{
            "person": "a", "status": "verified", "target": "a" * 20,
            "first_alignment": {"unique": True, "operations": edits},
        }], reps=50)
        self.assertEqual(report["observed_clustered_fraction"], 1)
        self.assertEqual(report["status"], "insufficient_support")


if __name__ == "__main__":
    unittest.main()
