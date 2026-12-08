import unittest
from unittest.mock import patch

from motor_v2_eval import BrowserBounce, correction_comparison, labelled_words, word_candidates


def down(text):
    return [{"kind": "down", "key": key} for key in text]


class EvaluationTests(unittest.TestCase):
    def test_word_decision_precedes_personal_repair(self):
        row = {"target": "the man", "events": down("teh ") +
               [{"kind": "down", "key": "Backspace"}] * 4 + down("the man")}
        snapshots, submitted, _ = word_candidates(row)
        self.assertEqual(submitted, "the man")
        self.assertEqual([(raw, previous, target) for raw, previous, target, _ in labelled_words(row, snapshots)],
                         [("teh", "", "the")])
        with patch("motor_v2_eval.live_word", return_value="the") as predict:
            report = correction_comparison([row])["live_ranker"]
        predict.assert_called_once_with("teh", "")
        self.assertEqual(report["all"]["true_fixes"], 1)
        counterfactual = report["frozen_human_edits_counterfactual"]
        self.assertEqual(counterfactual["final_cer"], 0)
        self.assertEqual(counterfactual["attempts_with_later_edits_superseding_changes"], 1)

    def test_production_bounce_filter_boundaries_and_repeat(self):
        events = [
            {"kind": kind, "ms": ms, "key": key, "code": code, "repeat": repeat}
            for kind, ms, key, code, repeat in (
                ("down", 0, "a", "KeyA", False), ("down", 10, "a", "KeyA", True),
                ("up", 30, "a", "KeyA", False), ("down", 40, "a", "KeyA", False),
                ("up", 55, "a", "KeyA", False), ("boundary", 56, "end", None, False),
                ("down", 65, "a", "KeyA", False),
            )
        ]
        with BrowserBounce() as harness:
            blocked = harness.run(events, [{"threshold": 33, "keys": {}},
                                           {"threshold": 33, "keys": {"KeyA": 10}}])
        self.assertEqual(blocked, [{3}, set()])


if __name__ == "__main__":
    unittest.main()
