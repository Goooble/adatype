"""Exercise the live API with a deterministic motor-v2 fixture."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from evaluate_live_practice import general_control, run
from live_practice_sim import SimulatedProfile
from store import database, issued_exercise
from test_motor_v2_sim import DONOR


class LivePracticeEvaluationTests(unittest.TestCase):
    def test_stationary_calibration_through_isolated_api(self):
        person = SimulatedProfile(str(uuid5(NAMESPACE_URL, "adatype:test-fixture")), "control", DONOR)
        with TemporaryDirectory() as directory:
            existing_db = str(Path(directory) / "real-profile.sqlite3")
            with patch.dict(os.environ, {"ADATYPE_DB": existing_db}):
                first = run([person], 2, 702)
                second = run([person], 2, 702)
                self.assertEqual(os.environ["ADATYPE_DB"], existing_db)
                self.assertFalse(Path(existing_db).exists())
        self.assertEqual(first, second)
        results = first["pooled"]
        self.assertEqual(results["round_types"]["identical_prompt"], 2)
        for arm in results["arms"].values():
            self.assertEqual(arm["attempts"], 2)
            self.assertEqual(arm["usable_traces"], 2)
            self.assertEqual(arm["persisted_model_updates"], 0)
        self.assertFalse(any(results["consistency_checks"].values()))

    def test_general_control_replaces_only_middle_and_reindexes_assessments(self):
        source = {
            "text": "then that this these then that", "target": "gap:th",
            "practice_words": ["this", "these"] + ["the"] * 8,
            "spans": [[0, 9], [21, 30]], "x": [0] * 11, "intensity": 70,
        }
        with TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"ADATYPE_DB": str(Path(directory) / "test.sqlite3")}):
                with database() as connection:
                    connection.execute("INSERT INTO profiles VALUES ('control')")
                exercise_id, control = general_control("control", source, "z")
                with database() as connection:
                    self.assertEqual(issued_exercise(connection, "control", exercise_id), (control, None))
        self.assertNotEqual(control["practice_words"], source["practice_words"])
        self.assertEqual(len(control["practice_words"]), len(source["practice_words"]))
        self.assertEqual(control["target"], source["target"])
        self.assertTrue(all(control["text"][first:last] == "then that" for first, last in control["spans"]))
        self.assertNotIn("z", control["text"])
        self.assertEqual(source["text"], "then that this these then that")


if __name__ == "__main__":
    unittest.main()
