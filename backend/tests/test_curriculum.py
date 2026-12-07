from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from curriculum import EVIDENCE_WINDOW, learner, practice_prompt, score_lesson
from main import app
from store import database


class CurriculumTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict("os.environ", {"ADATYPE_DB": str(Path(directory.name) / "test.sqlite3")})
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(app)
        profile = self.client.post("/api/v1/profiles")
        self.assertEqual(profile.status_code, 201)
        self.profile = profile.json()["id"]
        self.base = f"/api/v1/profiles/{self.profile}/curriculum"

    def lesson(self, keys="ad", mode="practice"):
        response = self.client.post(self.base + "/lesson", json={"keys": keys, "mode": mode})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["lesson"]

    def record(self, lesson, text="", skipped=False):
        response = self.client.post(self.base + "/attempt", json={
            "lesson_id": lesson["id"], "text": text, "skipped": skipped,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_live_curriculum_tracks_observed_attempts_and_retries(self):
        self.assertEqual(self.client.get(self.base).json()["keys"], "")
        first = self.lesson("D a a")
        self.assertEqual(self.lesson(), first)
        self.assertEqual(first["stage"], "locate")
        first_report = self.record(first, first["text"][0].upper())
        self.assertEqual(first_report["result"]["attempted"], 1)
        self.assertEqual(first_report["result"]["target_characters"], 6)
        self.assertEqual(first_report["state"]["attempts"], 1)
        retry = self.record(first, "different text")
        self.assertEqual(retry["result"], first_report["result"])
        self.assertEqual(retry["state"]["attempts"], 1)
        self.assertEqual(self.client.get(self.base).json(), first_report["state"])
        self.assertEqual(self.client.get(self.base.removesuffix("/curriculum") + "/progress").json(), [])
        with database() as connection:
            row = connection.execute("SELECT * FROM curriculum_lessons").fetchone()
            self.assertNotIn("different text", repr(tuple(row)))
            self.assertIsNone(first_report["state"]["lesson"])

    def test_skip_is_idempotent_and_focus_moves_where_possible(self):
        first = self.lesson()
        declined = self.record(first, skipped=True)
        self.assertEqual(declined["state"]["attempts"], 0)
        self.assertEqual(declined["result"]["attempted"], 0)
        self.assertTrue(declined["result"]["skipped"])
        self.assertEqual(declined, self.record(first, "irrelevant", True))
        self.assertNotEqual(self.lesson()["focus"], first["focus"])

    def test_probes_are_new_matched_and_do_not_update_the_model(self):
        first = self.lesson("ads")
        learned = self.record(first, first["text"])["state"]["key_evidence"]
        probe_one = self.lesson("ads", "probe")
        self.assertEqual(probe_one["stage"], "transfer")
        scored = self.record(probe_one, probe_one["text"])
        self.assertEqual(scored["state"]["key_evidence"], learned)
        self.assertEqual(scored["state"]["probes"], 1)
        probe_two = self.lesson("ads", "probe")
        self.assertNotEqual(probe_one["text"], probe_two["text"])
        self.assertEqual(Counter(probe_one["text"]), Counter(probe_two["text"]))
        self.assertTrue(set(probe_two["text"]) <= set("ads "))
        self.record(probe_two, skipped=True)
        self.assertEqual(len(self.client.get(self.base).json()["probe_history"]), 1)
        self.assertEqual(self.client.post(self.base + "/lesson", json={"keys": "d", "mode": "probe"}).status_code, 422)

    def test_scored_reachable_tracks_and_profiles_are_isolated(self):
        lesson = self.lesson()
        self.record(lesson, lesson["text"])
        new_profile = self.client.post("/api/v1/profiles").json()["id"]
        other = f"/api/v1/profiles/{new_profile}/curriculum"
        response = self.client.post(other + "/attempt", json={"lesson_id": lesson["id"], "text": "a"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(other).json()["attempts"], 0)
        self.lesson("f")
        self.assertEqual(self.client.get(self.base).json()["attempts"], 0)
        self.lesson("ad")
        self.assertEqual(self.client.get(self.base).json()["attempts"], 1)
        self.assertEqual(self.client.delete(self.base.removesuffix("/curriculum")).status_code, 204)
        with database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM curriculum_lessons").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM curriculum_state").fetchone()[0], 0)

    def test_model_combines_ready_subset_when_other_keys_struggle(self):
        model = {"a": [6, 6], "d": [6, 6], "s": [20, 0]}
        combination, stage, _, explanation = practice_prompt("ads", model, "nonce", 3)
        self.assertEqual(stage, "combine")
        self.assertEqual(set(combination.replace(" ", "")), {"a", "d"})
        self.assertIn("2 of 3", explanation)
        _, stage, focus, _ = practice_prompt("ads", model, "nonce", 4)
        self.assertEqual((stage, focus), ("locate", "s"))

    def test_scoring_folds_case_and_treats_spaces_as_visual_separators(self):
        self.assertEqual(score_lesson("aa aa aa", "A A AAAA"),
                         ({"attempted": 6, "correct": 6, "target_characters": 6}, {"a": [6, 6]}))
        score, _ = score_lesson("aa aa aa", "aax")
        self.assertEqual((score["attempted"], score["correct"]), (3, 2))
        self.assertAlmostEqual(learner("a", {"a": [6, 6]})[0]["estimate"], .8)

    def test_recent_evidence_is_capped_per_key_without_forgetting_rare_keys(self):
        first = self.lesson("ad")
        self.assertEqual(first["focus"], "a")
        self.record(first, first["text"])
        for _ in range(26):
            current = self.lesson("ad")
            self.assertEqual(current["focus"], "d")
            self.record(current, "xxxxxx")
        state = self.client.get(self.base).json()
        self.assertEqual(state["model"]["evidence_window_unit"], "scored_drills_per_key")
        self.assertEqual(state["key_evidence"][0]["opportunities"], 6)
        self.assertEqual(state["key_evidence"][1]["opportunities"], 6 * EVIDENCE_WINDOW)


if __name__ == "__main__":
    unittest.main()
