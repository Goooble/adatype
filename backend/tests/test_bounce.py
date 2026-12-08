from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from bounce import Gate, calibrate, calibrate_after_attempt, exact_matches, load_state, new_state, observations, repeat_gaps, save_state
from bounce_model import fit_thresholds
from main import app
from simulator import demo_bounce_attempts
from phrases import PRACTICE_PHRASES
from store import database


class Typing:
    def __init__(self):
        self.events = []
        self.shown = ""

    def event(self, kind, key, **data):
        self.events.append({"kind": kind, "key": key, "ms": len(self.events) * 10, **data})

    def edit(self, name, start, removed, inserted):
        self.shown = self.shown[:start] + inserted + self.shown[start + len(removed):]
        self.event("edit", name, edit={"start": start, "removed": removed, "inserted": inserted,
                                       "after": self.shown})

    def type(self, text, suppressed=()):
        for position, char in enumerate(text):
            code = "Space" if char == " " else "Key" + char.upper()
            decision = "bounce" if position in suppressed else "accepted"
            self.event("down", char, code=code, eligible=True, at_end=True, decision=decision)
            if decision == "accepted":
                self.edit("insertText", len(self.shown), "", char)
            self.event("up", char, code=code)

    def backspace(self):
        self.event("down", "Backspace", code="Backspace", decision="accepted")
        self.edit("deleteContentBackward", len(self.shown)-1, self.shown[-1], "")


class BounceTests(unittest.TestCase):
    def labels(self, target, typing):
        return [(row["key"], row["label"]) for row in observations(target, typing.events)]

    def test_distinguishes_extra_runs_and_suppressed_intent(self):
        typing = Typing()
        typing.type("catt on the hill", suppressed=(3, 14))
        self.assertEqual(typing.shown, "cat on the hil")
        self.assertEqual(self.labels("cat on the hill", typing),
                         [("KeyT", "accidental"), ("KeyL", "intentional")])

    def test_ambiguous_partial_run_and_explicit_repair(self):
        typing = Typing()
        typing.type("a balll rolled")
        self.assertNotIn(("KeyL", "accidental"), self.labels("a ball rolled", typing))
        self.assertNotIn(5, exact_matches("a ball rolled", "a balll rolled", prefix=False))

        typing = Typing()
        typing.type("a balll")
        typing.backspace()
        typing.type(" rolled")
        self.assertEqual([label for label in self.labels("a ball rolled", typing) if label[0] == "KeyL"],
                         [("KeyL", "intentional"), ("KeyL", "accidental"), ("KeyL", "intentional")])

    def test_correction_and_held_repeat_do_not_become_physical_observations(self):
        typing = Typing()
        typing.type("t")
        typing.event("down", "t", code="KeyT", eligible=True, repeat=True, decision="accepted", at_end=True)
        typing.edit("insertText", 1, "", "t")
        typing.backspace()
        typing.type("eh ")
        typing.edit("correction", 0, "teh", "the")
        typing.type("ball rolled")
        self.assertEqual(self.labels("the ball rolled", typing), [("KeyL", "intentional"), ("KeyL", "intentional")])

    def test_boundaries_missing_releases_and_os_repeats(self):
        typing = Typing()
        typing.type("a")
        typing.event("boundary", "blur")
        typing.type("a")
        typing.event("down", "a", code="KeyA", eligible=True, repeat=True)
        typing.type("aa", suppressed=(0,))
        self.assertEqual([(index, gap) for index, _, gap in repeat_gaps(typing.events)], [(8, 20), (10, 10)])
        typing.events.pop(9)
        self.assertEqual(len(list(repeat_gaps(typing.events))), 1)

    def test_needs_fresh_attempts_and_replaces_only_when_improved(self):
        settings = (0, 250, 3, Gate(4, 2, 2), Gate(4, 2, 2), 2)

        def samples(number, fast, slow=150):
            return number, [{"key": "KeyL", "repeat_interval_ms": gap, "label": label}
                            for gap, label in [(fast, "accidental"), (slow, "intentional")]]

        state = new_state()
        entries = [samples(i, 40) for i in range(1, 4)]
        calibrate(state, entries, settings)
        self.assertIsNone(state["personal_ms"])
        entries.append(samples(4, 40))
        calibrate(state, entries, settings)
        self.assertEqual(state["personal_ms"], 41)
        self.assertEqual(state["keys"], {})
        calibrate(state, entries, settings)
        self.assertEqual(state["checks"], 1)
        # First block at the new timing cannot be used to fit and validate itself.
        entries.extend([samples(5, 60), samples(6, 60)])
        calibrate(state, entries, settings)
        self.assertEqual(state["personal_ms"], 41)
        entries.extend([samples(7, 60), samples(8, 60)])
        calibrate(state, entries, settings)
        self.assertEqual(state["personal_ms"], 61)
        entries.extend([samples(9, 60, 55), samples(10, 60, 55)])
        calibrate(state, entries, settings)
        self.assertEqual(state["personal_ms"], 61)

    def test_uses_calibrated_global_for_unseen_keys_and_validates_key_improvement(self):
        settings = (0, 250, 3, Gate(4, 2, 2), Gate(4, 2, 2), 2)
        rows = []
        for number in range(1, 5):
            attempt = [{"key": "KeyL", "repeat_interval_ms": gap, "label": label}
                       for gap, label in [(70, "accidental"), (100, "intentional")]]
            attempt += [{"key": "KeyT", "repeat_interval_ms": gap, "label": label}
                        for gap, label in [(30, "accidental"), (55, "intentional")]]
            rows.append((number, attempt))
        state = new_state()
        calibrate(state, rows, settings)
        self.assertEqual(state["personal_ms"], 31)
        self.assertEqual(state["keys"], {"KeyL": 71})

    def test_logistic_model_pools_sparse_keys_and_separates_supported_keys(self):
        def pair(key, extra, deliberate):
            return [{"key": key, "repeat_interval_ms": gap, "label": label}
                    for gap, label in [(extra, "accidental"), (deliberate, "intentional")]]

        self.assertEqual(fit_thresholds([], 33, 250, 3), (33, {}))
        most = pair("KeyL", 61, 145) * 30 + pair("KeyT", 24, 44) * 30
        profile, keys = fit_thresholds(most + pair("KeyR", 61, 145), 33, 250, 3)
        self.assertLess(keys["KeyT"], profile)
        self.assertLessEqual(profile, keys["KeyR"])
        self.assertLess(keys["KeyR"], keys["KeyL"])
        restrictive, _ = fit_thresholds(most, 33, 250, 12)
        self.assertLess(restrictive, profile)

    def test_logistic_calibration_preserves_observed_intent_and_reuses_legacy_evidence(self):
        state = new_state()
        state["checked"]["live"] = 2
        fast = {"key": "KeyT", "repeat_interval_ms": 8, "label": "accidental"}
        intentional = {"key": "KeyT", "repeat_interval_ms": 20, "label": "intentional"}
        calibrate_after_attempt(state, [(1, [fast])])
        self.assertEqual(state["checks"], 0)
        entries = [(1, [fast]), (2, [intentional])]
        calibrate_after_attempt(state, entries)
        self.assertEqual(state["personal_ms"], 20)
        calibrate_after_attempt(state, entries)
        self.assertEqual(state["checks"], 1)


class BounceProfileTests(unittest.TestCase):
    def test_completed_phrases_fit_and_publish_logistic_thresholds(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {
            "ADATYPE_DB": str(Path(directory) / "test.sqlite3"),
        }):
            client = TestClient(app)
            base = "/api/v1/profiles"
            profile = base + "/" + client.post(base).json()["id"]
            phrase_id = 8
            session = str(uuid4())
            traces = demo_bounce_attempts(PRACTICE_PHRASES[phrase_id])
            for index in range(15):
                typed, duration, events, trace = next(traces)
                response = client.post(profile + "/attempts", json={
                    "id": str(uuid4()), "phrase_id": phrase_id, "raw": typed, "final": typed,
                    "elapsed_ms": duration, "manual_corrections": 0, "assisted": False,
                    "events": events, "bounce_trace": {
                        "version": 1, "session_id": session, "events": trace,
                    },
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()["bounce"]
                self.assertEqual(result["checks"], index + 1)
                self.assertFalse(result["enabled"])
            self.assertLessEqual(result["personal_ms"], 47)
            self.assertLess(result["personal_ms"], result["keys"]["KeyL"])
            self.assertLess(result["keys"]["KeyL"], result["keys"]["KeyT"])
            response = client.put(profile + "/bounce-keys", json={"action": "recalibrate"})
            self.assertEqual(response.json()["checks"], 15)

    def test_recording_retry_reset_and_profile_cascade(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {
            "ADATYPE_DB": str(Path(directory) / "test.sqlite3"),
        }):
            client = TestClient(app)
            base = "/api/v1/profiles"
            profile = base + "/" + client.post(base).json()["id"]
            self.assertFalse(client.get(profile + "/bounce-keys").json()["enabled"])
            self.assertEqual(client.get(base + "/bounce-keys/defaults").json()["default_ms"], 33)
            self.assertTrue(client.put(profile + "/bounce-keys", json={"action": "enable"}).json()["enabled"])
            typing = Typing()
            target = PRACTICE_PHRASES[0]
            typing.type(target.replace("robin", "rrobin"), suppressed=(3,))
            attempt = {"id": str(uuid4()), "phrase_id": 0, "raw": target, "final": target,
                       "elapsed_ms": 1000, "manual_corrections": 0, "assisted": True,
                       "bounce_trace": {"version": 1, "generation": 0, "session_id": str(uuid4()),
                                        "events": typing.events}}
            saved = client.post(profile + "/attempts", json=attempt)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["bounce"]["filtered"], 1)
            self.assertEqual(saved.json()["bounce"]["likely_accidental_filtered"], 1)
            self.assertEqual(client.post(profile + "/attempts", json=attempt).json(), saved.json())
            disabled = client.put(profile + "/bounce-keys", json={"action": "disable"})
            self.assertFalse(disabled.json()["enabled"])
            reset = client.put(profile + "/bounce-keys", json={"action": "reset"}).json()
            self.assertEqual(reset["filtered"], 0)
            self.assertFalse(reset["enabled"])
            self.assertEqual(reset["generation"], 1)
            self.assertEqual(len(client.get(profile + "/progress").json()), 1)
            late = client.post(profile + "/attempts", json=attempt | {"id": str(uuid4())}).json()
            self.assertEqual(late["bounce"]["accidental"], 0)
            attempt["bounce_trace"]["generation"] = 1
            client.post(profile + "/attempts", json=attempt | {"id": str(uuid4())})
            with database() as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM bounce_attempts").fetchone()[0], 1)
            client.delete(profile)
            with database() as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM bounce_attempts").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT count(*) FROM bounce_profiles").fetchone()[0], 0)

    def test_new_fallback_does_not_activate_legacy_global_only_profiles(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {
            "ADATYPE_DB": str(Path(directory) / "test.sqlite3"),
        }), database() as connection:
            profile_id = str(uuid4())
            connection.execute("INSERT INTO profiles VALUES (?)", (profile_id,))
            previous = new_state() | {"enabled": True}
            previous.pop("settings_version")
            save_state(connection, profile_id, previous)
            self.assertFalse(load_state(connection, profile_id)["enabled"])
            save_state(connection, profile_id, previous | {"personal_ms": 41})
            self.assertTrue(load_state(connection, profile_id)["enabled"])
