from collections import Counter
import unittest
from unittest.mock import patch

from week5_correction import MotorCorrection, collapse_long_runs, filter_repeats, supported_edits


class Week5CorrectionTests(unittest.TestCase):
    def test_repeat_candidates_preserve_intentional_double_letters(self):
        self.assertEqual(list(collapse_long_runs("letter")), [])
        self.assertEqual(list(collapse_long_runs("letttter")), ["leter", "letter"])

    def test_personal_evidence_requires_matching_observed_edits_and_motor_support(self):
        history = Counter({("T", ""): 1, ("t", ""): 1, ("E", "e"): 4, ("u", "i"): 3})
        motor = Counter({("t", ""): 8, ("e", "e"): 8})
        self.assertEqual(supported_edits(history, motor, 2), {("t", ""): 2})
        self.assertFalse(supported_edits(history, motor, 3))

    def test_personal_rule_preserves_pooled_and_abstains_without_matching_edit(self):
        model = MotorCorrection({"edits": [], "train_prompt_language": []})
        with patch.object(model, "geometry", return_value="letter") as geometry:
            self.assertEqual(model.personalize("leter", "", "later", {("t", ""): 2}, "motor_runs"), "later")
            geometry.assert_not_called()
            self.assertEqual(model.personalize("leter", "", "leter", {("a", ""): 2}, "motor_runs"), "leter")
            self.assertEqual(model.personalize("leter", "", "leter", {("t", ""): 2}, "motor_runs"), "letter")

    def test_filtered_calibration_uses_post_repair_text(self):
        row = {"words": [
            {"target": "letter", "initial": "lettter", "final": "lettter", "filtered": "letter", "repair_actions": 0},
            {"target": "boat", "initial": "boaa", "final": "boat", "filtered": "boa", "repair_actions": 2},
        ]}
        filtered = filter_repeats(row)
        self.assertEqual([w["initial"] for w in filtered["words"]], ["letter", "boa"])
        self.assertEqual([w["final"] for w in filtered["words"]], ["letter", "boat"])
        self.assertEqual(row["words"][0]["initial"], "lettter")


if __name__ == "__main__":
    unittest.main()
