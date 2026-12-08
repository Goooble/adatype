from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import learned_corrector as lc
from main import app
from phrases import PRACTICE_PHRASES


class LearnedCorrectorTests(unittest.TestCase):
    def test_model_is_loaded_and_features_match(self):
        self.assertTrue(lc.ready())
        self.assertEqual(len(lc.model()["weights"]), len(lc.FEATURES))

    def test_candidates_cover_single_and_double_edits(self):
        for typed, intended in [("rrobin", "robin"), ("lannded", "landed"), ("recieve", "receive"),
                                ("restaraunt", "restaurant"), ("lnded", "landed")]:
            self.assertIn(intended, lc.generated(typed), typed)

    def test_fixes_typos_and_leaves_clean_words(self):
        self.assertEqual(lc.propose("rrobin", "a")["replacement"], "robin")
        self.assertEqual(lc.propose("recieve")["replacement"], "receive")
        self.assertEqual(lc.propose("THIER")["replacement"], "THEIR")
        for word in ("window", "garden", "about", "Zoya"):
            self.assertIsNone(lc.propose(word), word)
        self.assertIsNone(lc.propose("a"))
        self.assertIsNone(lc.propose("it's"))

    def test_word_pairs_align_around_skipped_and_merged_words(self):
        self.assertEqual(lc.word_pairs("a robin landed", "a rrobin landed"),
                         [("a", "a", ""), ("rrobin", "robin", "a"), ("landed", "landed", "robin")])
        self.assertEqual(lc.word_pairs("one two three", "onetwo three"), [("three", "three", "two")])

    def test_habits_change_the_ranking_and_state_is_json(self):
        state = lc.new_state()
        typed = "bsd"
        before = {c: p for c, p in zip(*self.ranked(typed, state))}
        for _ in range(12):
            lc.learn(state, "dsal", "deal")
            lc.learn(state, "bsst", "best")
        after = {c: p for c, p in zip(*self.ranked(typed, state))}
        self.assertGreater(after["bed"], before["bed"])
        self.assertGreater(state["updates"], 20)
        self.assertEqual(lc.summary(state)["habits"][0]["pattern"], "sub:e>s")
        import json
        self.assertEqual(json.loads(json.dumps(state))["words"], state["words"])

    def test_rejection_is_remembered(self):
        state = lc.new_state()
        before = lc.propose("garen", "", state)
        self.assertIsNotNone(before)
        for _ in range(4):
            lc.learn(state, "garen", "garen", rejected=before["replacement"])
        self.assertTrue(lc.propose("garen", "", state) is None
                        or lc.propose("garen", "", state)["probability"] < before["probability"])

    def test_one_rejection_stops_automatic_change_and_two_stop_the_suggestion(self):
        state = lc.new_state()
        self.assertTrue(lc.propose("teh", "", state)["automatic"])
        lc.learn(state, "teh", "teh", rejected="the")
        once = lc.propose("teh", "", state)
        self.assertEqual(once["replacement"], "the")
        self.assertFalse(once["automatic"])
        lc.learn(state, "teh", "teh", rejected="the")
        self.assertIsNone(lc.propose("teh", "", state))

    def test_rejection_is_specific_and_accepting_again_restores_the_suggestion(self):
        state = lc.new_state()
        for _ in range(2):
            lc.learn(state, "teh", "teh", rejected="the")
        self.assertIsNotNone(lc.propose("wiht", "", state))
        lc.learn(state, "teh", "the")
        self.assertEqual(lc.propose("teh", "", state)["replacement"], "the")
        self.assertFalse(lc.propose("teh", "", state)["automatic"])
        for _ in range(2):
            lc.learn(state, "teh", "the")
        self.assertTrue(lc.propose("teh", "", state)["automatic"])

    @staticmethod
    def ranked(typed, state):
        candidates = lc.candidate_set(typed, state)
        return candidates, lc.rank(typed, "", state, candidates)[1]


class LearnedCorrectorApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.patch = patch.dict("os.environ", {"ADATYPE_DB": str(Path(self.folder.name) / "test.sqlite3")})
        self.patch.start()
        self.client = TestClient(app)
        self.profile = self.client.post("/api/v1/profiles").json()["id"]
        self.base = f"/api/v1/profiles/{self.profile}"

    def tearDown(self):
        self.patch.stop()
        self.folder.cleanup()

    def test_guest_and_profile_corrections_include_probability(self):
        guest = self.client.post("/api/v1/profiles/correction", json={"word": "rrobin", "previous": "a"}).json()
        own = self.client.post(self.base + "/correction", json={"word": "rrobin", "previous": "a"}).json()
        self.assertEqual(guest["replacement"], "robin")
        self.assertTrue(own["automatic"] and 0 < own["probability"] <= 1)

    def test_feedback_updates_once_and_can_be_reset(self):
        item = {"id": str(uuid4()), "original": "thhe", "replacement": "the", "accepted": True}
        for _ in range(2):
            self.assertEqual(self.client.put(self.base + "/feedback", json=item).status_code, 204)
        summary = self.client.get(self.base + "/corrector").json()
        self.assertEqual((summary["updates"], summary["errors"]), (1, 1))
        item["accepted"] = False
        self.client.put(self.base + "/feedback", json=item)
        self.assertEqual(self.client.get(self.base + "/corrector").json()["updates"], 2)
        self.assertEqual(self.client.delete(self.base + "/corrector").status_code, 204)
        self.assertEqual(self.client.get(self.base + "/corrector").json()["updates"], 0)

    def test_practice_attempt_teaches_the_word_level_habit(self):
        target = PRACTICE_PHRASES[0]
        raw = target.replace("robin", "rrobin").replace("garden", "gaarden")
        body = {"id": str(uuid4()), "phrase_id": 0, "raw": raw, "final": raw, "elapsed_ms": 9000,
                "manual_corrections": 0, "assisted": False, "events": []}
        self.assertEqual(self.client.post(self.base + "/attempts", json=body).status_code, 200)
        self.client.post(self.base + "/attempts", json=body)  # retry is idempotent
        summary = self.client.get(self.base + "/corrector").json()
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(summary["words"], len([w for w in target.split() if len(w) > 1]))
        self.assertTrue(any(h["pattern"].startswith("dup:") for h in summary["habits"]))

    def test_unknown_profile_and_fallback(self):
        self.assertEqual(self.client.get(f"/api/v1/profiles/{uuid4()}/corrector").status_code, 404)
        with patch.dict("os.environ", {"ADATYPE_CORRECTOR": "heuristic"}):
            self.assertFalse(lc.ready())
            proposal = self.client.post("/api/v1/profiles/correction", json={"word": "windoow", "previous": ""}).json()
            self.assertEqual(proposal["replacement"], "window")
            self.assertNotIn("probability", proposal)


if __name__ == "__main__":
    unittest.main()
