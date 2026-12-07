from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from explanation import exercise_explanation, live_selection_history
from main import app
from phrases import PRACTICE_PHRASES
from practice import practice_stats, recommend
from store import database, history
from typing_model import metrics


class ExplanationApiTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict("os.environ", {"ADATYPE_DB": str(Path(folder.name) / "test.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        priors = patch("main.research_artifacts", return_value={})
        priors.start()
        self.addCleanup(priors.stop)
        self.client = TestClient(app)
        self.id = self.client.post("/api/v1/profiles").json()["id"]
        self.url = f"/api/v1/profiles/{self.id}"

    def save(self, raw, final=None, events=None):
        return self.client.post(self.url + "/attempts", json={
            "id": str(uuid4()), "phrase_id": 0, "raw": raw, "final": raw if final is None else final,
            "elapsed_ms": 1000, "manual_corrections": 0, "assisted": final is not None,
            "events": events or [],
        })

    def test_early_finish_scores_full_phrase_and_trains_only_on_attempted_text(self):
        result = self.save("a robim", final="a robin")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), metrics(PRACTICE_PHRASES[0], "a robin", 1000, 0))
        with database() as connection:
            row, = history(connection, self.id)
        self.assertEqual(row["stats"]["edits"], [["n", "m", 1]])
        self.assertEqual(row["practice"]["errors"]["n"], 1)
        self.assertNotIn("raw", row)
        self.assertNotIn("final", row)

    def test_paste_is_never_saved_and_composition_is_not_learning_evidence(self):
        paste = self.save("test", events=[{"kind": "boundary", "key": "paste", "ms": 0}])
        self.assertEqual(paste.status_code, 422)
        self.assertEqual(self.client.get(self.url + "/progress").json(), [])
        composition = self.save("test", events=[{"kind": "boundary", "key": "composition", "ms": 0}])
        self.assertEqual(composition.status_code, 200)
        with database() as connection:
            row, = history(connection, self.id)
        self.assertEqual(row["stats"]["edits"], [])
        self.assertIsNone(row["practice"])
        self.assertEqual(self.client.get(self.url + "/exercise").json()["explanation"]["eligible_attempts"], 0)

    def test_exercise_explanation_reports_pace_only_after_timing_observations(self):
        response = self.client.get(self.url + "/exercise").json()
        self.assertEqual(response["reason"], "Calibration")
        self.assertEqual(response["explanation"]["eligible_attempts"], 0)
        self.assertIsNone(response["explanation"]["observed_pace_ms"])
        target = PRACTICE_PHRASES[0]
        for _ in range(3):
            events = [{"kind": "down", "key": key, "ms": index * 200}
                      for index, key in enumerate(target[:6])]
            self.assertEqual(self.save(target, events=events).status_code, 200)
        response = self.client.get(self.url + "/exercise").json()
        self.assertEqual(response["explanation"]["eligible_attempts"], 3)
        self.assertEqual(response["explanation"]["observed_pace_ms"], 200)
        self.assertEqual(response["estimated_seconds"], round((len(response["text"]) - 1) * .2, 1))
        self.assertIsNotNone(response["explanation"]["pace_budget_seconds"])

    def test_correction_reports_only_observed_personal_edit_evidence(self):
        query = {"word": "teh"}
        guest = self.client.post("/api/v1/profiles/correction", json=query).json()
        self.assertEqual(guest["replacement"], "the")
        self.assertEqual(guest["explanation"]["automatic_rule"], "common_transposition")
        self.assertEqual(guest["explanation"]["personal_edit_observations"], 0)
        self.assertEqual(guest["explanation"]["edit_kinds"], ["transposition"])
        self.assertFalse(guest["explanation"]["uses_runtime_priors"])
        record = {"id": str(uuid4()), "original": "teh", "replacement": "the", "accepted": True}
        self.assertEqual(self.client.put(self.url + "/feedback", json=record).status_code, 204)
        adjusted = self.client.post(self.url + "/correction", json=query).json()
        self.assertEqual(adjusted["explanation"]["personal_edit_observations"], 1)
        self.assertEqual(self.client.put(self.url + "/feedback",
                                         json=record | {"accepted": False}).status_code, 204)
        adjusted = self.client.post(self.url + "/correction", json=query).json()
        self.assertEqual(adjusted["explanation"]["personal_edit_observations"], 0)


class ExerciseEvidenceTests(unittest.TestCase):
    def test_capital_tie_uses_menu_order_below_threshold_and_targets_repeated_misses(self):
        def row(index, typed):
            return {"phrase_id": index, "practice": practice_stats("A Brief Note", typed, [], 0)}

        clean = [row(4, "A Brief Note"), row(3, "A Brief Note"), row(2, "A Brief Note")]
        isolated = [row(5, "a brief note"), *clean]
        recurring = [row(6, "a Brief Note"), *isolated]
        options = ("A Brief Note", "a brief note")
        for history, preferred in ((clean, list(options)), (isolated, list(options)),
                                   (recurring, [options[0], options[0]])):
            ranking_rows = live_selection_history(history, "adaptive")
            picks = [recommend(ranking_rows, "adaptive", prompts=menu)["text"]
                     for menu in (options, options[::-1])]
            if history is recurring:
                self.assertEqual(picks, preferred)
            else:
                self.assertEqual(set(picks), set(preferred))
        self.assertEqual(isolated[0]["practice"]["errors"]["shift"], 3)
        masked = recommend(live_selection_history(isolated, "adaptive"), "adaptive", prompts=options)
        observed = exercise_explanation(masked, isolated, "adaptive")
        self.assertFalse(observed["capitalization_evidence_met"])
        self.assertNotIn("capital letters", masked["reason"])
        capitals = recommend(live_selection_history(recurring, "adaptive"), "adaptive", prompts=options)
        self.assertTrue(exercise_explanation(capitals, recurring, "adaptive")["capitalization_evidence_met"])

    def test_signals_use_raw_observations_for_selected_phrase_only(self):
        rows = [{"phrase_id": i + 2, "practice": practice_stats("abx", "avz", [], 0)}
                for i in range(9)]
        recommendation = recommend(rows, "weak", prompts=("ab", "qr"))
        self.assertEqual(recommendation["text"], "ab")
        explanation = exercise_explanation(recommendation, rows, "weak")
        self.assertEqual(explanation["signals"], [{"kind": "letter", "label": "b",
                                                   "observations": 9, "errors": 9}])
        self.assertIsNone(explanation["pace_budget_seconds"])


if __name__ == "__main__":
    unittest.main()
