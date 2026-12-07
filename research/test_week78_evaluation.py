"""Small checks for study isolation, denominators, and single-feature ablations."""
from collections import Counter
import unittest

import practice
from week78_evaluation import ProfileAblation, correction_counts, paired_ratio, verify_panels, word_edits


class Week78EvaluationTests(unittest.TestCase):
    def test_prompt_panels_disjoint_from_other_runs(self):
        verify_panels()

    def test_word_error_and_physical_press_denominators(self):
        row = {
            "target": "letter box", "elapsed_ms": 2000, "repair_ms": 0,
            "words": [
                {"target": "letter", "initial": "lettter", "repair_actions": 0},
                {"target": "box", "initial": "box", "repair_actions": 0},
            ],
            "events": [[0, "down", "t", False, False], [350, "down", "t", True, False]],
        }
        result = correction_counts(row, ["letter", "box"])
        self.assertEqual(result["correct_changes"], 1)
        self.assertEqual(result["final_word_errors"], 0)
        self.assertEqual(result["presses"], 1)
        self.assertEqual(result["produced"], 10)
        self.assertEqual(word_edits("letter box", "box letter"), 2)
        self.assertEqual(word_edits("letter box", "box"), 1)

    def test_ablations_keep_unrelated_signals(self):
        profile = practice.build_profile([])
        no_pace = ProfileAblation(profile, "without_pace")
        transition = ProfileAblation(profile, "without_transitions")
        repeat = ProfileAblation(profile, "without_repeat")
        self.assertGreater(no_pace.budget, 1e9)
        self.assertFalse(no_pace.observed_pace)
        self.assertEqual(transition.gap_excess("bo"), 0)
        self.assertEqual(transition.rate("bo"), profile.rates["transition"])
        self.assertEqual(transition.rate("b"), profile.rate("b"))
        self.assertEqual(repeat.rate("repeat:b"), profile.repeat_rate)
        self.assertEqual(repeat.gap_excess("bo"), profile.gap_excess("bo"))
        self.assertGreater(repeat.budget, profile.budget)

    def test_paired_identical_arm_is_exactly_zero(self):
        rows = [Counter(errors=7, eligible=12), Counter(errors=0, eligible=10)]
        result = paired_ratio(rows, rows, {"rate": ("errors", "eligible", 100)})
        self.assertEqual(result["rate"], {"difference": 0.0, "ci95": [0., 0.]})
