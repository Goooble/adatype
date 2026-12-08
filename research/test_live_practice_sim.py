"""Regression tests for the adapter, using small synthetic test fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from adaptive_practice import evidence_and_reward
from live_practice_sim import GENERATOR, SimulatedProfile, load_profiles, simulate_attempt, source_metadata
from main import Attempt
from motor_v2 import ONLINE, ONLINE_SHA, ROOT, SIDE_CARS, VERSION, digest, write_json
from motor_v2_sim import DEFAULT_CONFIG


def donor(**overrides):
    return {
        "cohort": "parkinsons",
        "blocks": [[[90, 150], [100, 200]]],
        "same_key": [20],
        "rate": 0,
        **overrides,
    }


class ProvenanceTests(unittest.TestCase):
    def test_repeatable_distinct_profiles_and_modified_fit_rejection(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fit = root / "fit.json"
            audit = root / "audit.json"
            lock = root / "freeze.json"
            donors = {str(i): donor(person=str(i)) for i in range(2)}
            write_json(fit, {"donors": donors, "pooled_by_cohort": {"parkinsons": donor()}})
            write_json(audit, {
                "version": VERSION,
                "sources": {ONLINE: ONLINE_SHA, **{name: expected for name, (_, expected) in SIDE_CARS.items()}},
                "online_records_sha256": "test-online-lock",
            })
            write_json(lock, {"version": VERSION, "config": DEFAULT_CONFIG,
                              "sources": {GENERATOR: digest(ROOT / GENERATOR)},
                              "inputs": {"fit.json": digest(fit), "audit.json": digest(audit),
                                         "online.jsonl": "test-online-lock"}})
            self.assertEqual(source_metadata(fit)["fit_sha256"], digest(fit))
            profiles = load_profiles(2, 10, fit)
            self.assertEqual(profiles, load_profiles(2, 10, fit))
            self.assertEqual(len({profile.id for profile in profiles}), 2)
            self.assertEqual(len({profile.donor["person"] for profile in profiles}), 2)
            with self.assertRaisesRegex(ValueError, "distinct donors"):
                load_profiles(3, 10, fit)
            fit.write_text("{}")
            with self.assertRaisesRegex(ValueError, "fit, audit, or generator differs"):
                source_metadata(fit)
            write_json(lock, {})
            with self.assertRaisesRegex(ValueError, "Malformed motor-v2 provenance"):
                source_metadata(fit)


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.profile_id = str(uuid4())

    def test_repaired_error_is_visible_to_live_raw_extractor(self):
        profile = SimulatedProfile(self.profile_id, "parkinsons", donor(
            rate=1, repair_rate=1, edits={"substitution": [["a", "s"]]},
            repairs=[{"kind": "substitution", "delay_ms": 200}],
        ))
        payload = simulate_attempt(profile, "a", 42)
        self.assertEqual(payload, simulate_attempt(profile, "a", 42))
        attempt = Attempt(id=uuid4(), phrase_id=1, **payload)
        self.assertEqual(attempt.raw, "a")
        self.assertEqual(attempt.final, "a")
        self.assertEqual(attempt.manual_corrections, 1)
        trace = attempt.bounce_trace.model_dump()
        self.assertEqual([event["key"] for event in trace["events"] if event["kind"] == "boundary"],
                         ["key-context"])
        evidence, reward = evidence_and_reward("a", trace, None, attempt.completion)
        self.assertIsNone(reward)
        self.assertEqual(evidence["errors"], {"error:a": 1})

    def test_held_repeats_are_observable_when_suppressed(self):
        profile = SimulatedProfile(self.profile_id, "parkinsons", donor(),
                                   {"prolonged_probability": 1, "prolonged_hold_ms": [425, 425]})
        payload = simulate_attempt(profile, "cab", 42, scenario="os_repeat", suppress_repeats=True)
        attempt = Attempt(id=uuid4(), phrase_id=1, **payload)
        self.assertTrue(attempt.assisted)
        self.assertEqual(attempt.final, "cab")
        trace = attempt.bounce_trace.model_dump()
        down = [event for event in trace["events"] if event["kind"] == "down"]
        self.assertEqual(sum(event["decision"] == "held" for event in down), 6)
        evidence, _ = evidence_and_reward("cab", trace, None, attempt.completion)
        self.assertEqual(evidence["errors"], {"repeat:c": 1, "repeat:a": 1, "repeat:b": 1})

    def test_bounce_decisions_pass_only_observable_events_to_harness(self):
        class BrowserStub:
            def run(self, events, policies):
                self.events, self.policies = events, policies
                return [{i for i, event in enumerate(events)
                         if event["kind"] == "down" and event["key"] == "a"} - {0}]

        browser = BrowserStub()
        profile = SimulatedProfile(self.profile_id, "parkinsons", donor(),
                                   {"bounce_probability": 1, "burst_probability": 0})
        settings = {"enabled": True, "default_ms": 24, "personal_ms": 17, "keys": {"KeyA": 22}}
        payload = simulate_attempt(profile, "a", 42, scenario="bounce_fast",
                                   browser=browser, bounce_settings=settings)
        attempt = Attempt(id=uuid4(), phrase_id=1, **payload)
        self.assertEqual(browser.policies, [{"threshold": 17, "keys": {"KeyA": 22}}])
        self.assertEqual(set(browser.events[0]), {"kind", "key", "code", "repeat", "ms"})
        self.assertTrue(attempt.assisted)
        self.assertEqual(attempt.final, "a")
        trace = attempt.bounce_trace.model_dump()
        blocked = [event for event in trace["events"] if event["decision"] == "bounce"]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["threshold_ms"], 22)
        evidence, _ = evidence_and_reward("a", trace, None, attempt.completion)
        self.assertEqual(evidence["errors"], {"repeat:a": 1})


if __name__ == "__main__":
    unittest.main()
