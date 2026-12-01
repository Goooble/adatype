import unittest
from random import Random

from motor_correction import score_trial
from motor_evaluate import replay
from motor_simulator import FAMILIES, simulate
from motor_timing import collect


class MotorFirstTests(unittest.TestCase):
    def test_simulated_text_replays_with_repeats_and_repairs(self):
        for family in FAMILIES:
            with self.subTest(family=family):
                args = ("Mira wrote a Little note", [[(110, 150)] * 20], family, .7)
                trial = simulate(*args, Random(12), .9)
                self.assertEqual(trial, simulate(*args, Random(12), .9))
                self.assertEqual(replay(trial["events"]), " ".join(w["final"] for w in trial["words"]))

    def test_gap_sensitivity_respects_source_boundaries(self):
        records = [(0, index * 1500, 100, 1500) for index in range(10)]
        bank = collect([("file", records)], "fixture", lambda name: "person", lambda row: row)
        self.assertFalse(bank["gaps"]["1000"])
        self.assertEqual(len(bank["gaps"]["2000"]["person"][0]), 9)
        self.assertEqual(bank["gaps"]["5000"], bank["gaps"]["2000"])

    def test_automated_fix_skips_only_the_planned_repair(self):
        source = {
            "words": [{"initial": "catt", "target": "cat", "repair_actions": 1, "repair_ms": 100},
                      {"initial": "dog", "target": "dog", "repair_actions": 0, "repair_ms": 0}],
            "elapsed_ms": 1000, "repair_ms": 100,
        }
        metrics, speed = score_trial(source, ["cat", "fog"])
        self.assertEqual(metrics["manual_actions"], 0)
        self.assertEqual(metrics["false_changes"], 1)
        self.assertEqual(metrics["final_errors"], 1)
        self.assertAlmostEqual(speed, 80)
