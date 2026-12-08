from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from main import app
from phrases import PHRASES
from store import database, history
from typing_model import align, choose_phrase, correction, metrics, summarize


class ModelTests(unittest.TestCase):
    def test_alignment_and_metrics(self):
        for target, observed in (("abc", "ac"), ("abc", "abbc"), ("ab", "ba"), ("abc", "abd")):
            with self.subTest(target=target, observed=observed):
                distance, steps = align(target, observed)
                self.assertEqual(distance, 1)
                self.assertEqual("".join(a for a, _ in steps), target)
                self.assertEqual("".join(b for _, b in steps), observed)
        self.assertEqual(metrics("test", "test", 1200, 2)["effective_wpm"], 40)

    def test_rollover_and_unmatched_release(self):
        events = [{"kind": kind, "key": key, "ms": time, "repeat": False}
                  for kind, key, time in [("down", "a", 0), ("down", "b", 50), ("up", "a", 70),
                                          ("up", "b", 90), ("down", "c", 100), ("boundary", "", 120),
                                          ("up", "c", 150)]]
        summary = summarize("abc", "abc", events)
        self.assertEqual(summary["latencies"], {"ab": 50})
        self.assertEqual(summary["holds"], {"a": 70, "b": 40})
        self.assertEqual(summary["flights"], {"ab": -20})

    def test_recommendation_respects_excluded_keys(self):
        first = choose_phrase([], "adaptive", avoid="b")
        self.assertNotIn("b", first[1])
        self.assertIsNone(choose_phrase([], "adaptive", avoid="abcdefghijklmnopqrstuvwxyz"))

    def test_correction_preserves_known_word(self):
        self.assertIsNone(correction("letter", "the"))
        self.assertEqual(correction("teh", "over")["replacement"], "the")
        self.assertTrue(correction("teh", "over")["automatic"])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.environment = patch.dict("os.environ", {"ADATYPE_DB": str(Path(self.folder.name) / "test.sqlite3")})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)
        response = self.client.post("/api/v1/profiles")
        self.assertEqual(response.status_code, 201)
        self.profile = "/api/v1/profiles/" + response.json()["id"]

    def attempt(self, **overrides):
        return {"id": str(uuid4()), "phrase_id": 0, "raw": PHRASES[0],
                "final": PHRASES[0], "elapsed_ms": 12_000,
                "manual_corrections": 0, "assisted": False, **overrides}

    def test_practice_save_retry_and_delete(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        self.assertEqual(self.client.get(self.profile + "/exercise").json()["id"], 0)
        payload = self.attempt()
        first = self.client.post(self.profile + "/attempts", json=payload)
        second = self.client.post(self.profile + "/attempts", json=payload | {"final": ""})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(len(self.client.get(self.profile + "/progress").json()), 1)
        self.assertEqual(self.client.get(self.profile + "/exercise").json()["id"], 1)
        self.assertEqual(self.client.delete(self.profile).status_code, 204)
        self.assertEqual(self.client.get(self.profile + "/progress").status_code, 404)
        with database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_feedback_undo_is_idempotent(self):
        row = {"id": str(uuid4()), "original": "teh", "replacement": "the", "accepted": True}
        self.assertEqual(self.client.put(self.profile + "/feedback", json=row).status_code, 204)
        self.assertEqual(self.client.put(self.profile + "/feedback", json=row | {"accepted": False}).status_code, 204)
        with database() as connection:
            rows = connection.execute("SELECT accepted FROM feedback").fetchall()
        self.assertEqual([r["accepted"] for r in rows], [0])

    def test_bad_event_order_is_rejected(self):
        events = [{"kind": "down", "key": "a", "ms": 100}, {"kind": "up", "key": "a", "ms": 50}]
        self.assertEqual(self.client.post(self.profile + "/attempts", json=self.attempt(events=events)).status_code, 422)

    def test_demo_is_scoped_to_its_own_profile(self):
        sample = self.client.post("/api/v1/profiles", params={"demo": True})
        demo = "/api/v1/profiles/" + sample.json()["id"]
        attempts = self.client.get(demo + "/progress").json()
        self.assertEqual(len(attempts), 19)
        self.assertTrue(all(row["timing_method"] == "simulated" for row in attempts))
        calibration = self.client.get(demo + "/bounce-keys").json()
        self.assertTrue(calibration["enabled"])
        self.assertLess(33, calibration["personal_ms"])
        self.assertLess(calibration["personal_ms"], calibration["keys"]["KeyL"])
        self.assertLess(calibration["keys"]["KeyL"], calibration["keys"]["KeyT"])
        self.assertEqual(self.client.get(self.profile + "/progress").json(), [])
        self.assertIsNone(self.client.get(self.profile + "/bounce-keys").json()["personal_ms"])

    def test_progress_marks_first_input_timing_and_supports_legacy_attempts(self):
        for payload in (self.attempt(), self.attempt(timing_method="first_input")):
            self.assertEqual(self.client.post(self.profile + "/attempts", json=payload).status_code, 200)
        rows = self.client.get(self.profile + "/progress").json()
        self.assertEqual([row["timing_method"] for row in rows], [None, "first_input"])

    def test_adaptive_practice_learns_from_assisted_attempts_and_returns_estimate(self):
        target = PHRASES[0]
        events = [{"kind": "down", "key": key, "ms": 500 * i}
                  for i, key in enumerate("a rob")]
        events.append({"kind": "down", "key": "b", "ms": 2400, "repeat": True})
        for _ in range(3):
            saved = self.client.post(self.profile + "/attempts", json=self.attempt(
                raw=target.replace("robin", "robim"), assisted=True, assistance_actions=1, events=events,
            ))
            self.assertEqual(saved.json()["cer"], 0)
        exercise = self.client.get(self.profile + "/exercise").json()
        self.assertTrue(exercise["reason"].startswith("Adaptive practice"))
        self.assertEqual(exercise["estimated_seconds"], (len(exercise["text"]) - 1) * .5)
        with database() as connection:
            saved = history(connection, self.profile.split("/")[-1])[0]
        self.assertEqual(saved["practice"]["errors"]["n"], 1)
        self.assertEqual(saved["practice"]["repeat_keys"]["b"], [1, 1])
        self.assertEqual(saved["practice"]["assistance_actions"], 1)

    def test_progress_includes_identity_and_completion_for_deduplication(self):
        payload = self.attempt(raw="a robim landed near the garden gate",
                               final="a robim landed near the garden gate",
                               timing_method="first_input", completion="automatic", finished_at_ms=1234567890)
        saved = self.client.post(self.profile + "/attempts", json=payload)
        self.assertEqual(saved.status_code, 200)
        self.assertGreater(saved.json()["cer"], 0)
        row, = self.client.get(self.profile + "/progress").json()
        self.assertEqual(row["attempt_id"], payload["id"])
        self.assertEqual(row["completion"], "automatic")
        self.assertEqual(row["finished_at_ms"], 1234567890)
