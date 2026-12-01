from dataclasses import replace
import unittest

from simulator import PATTERNS, profiles, simulate


class SimulatorTests(unittest.TestCase):
    def test_seeded_replay_and_edit_labels(self):
        profile = replace(profiles(3, 1)[0], difficult="abcdefghijklmopqrstuvwx", severity=1)
        target = "the quick fox crossed a narrow bridge"
        for pattern in PATTERNS:
            variant = replace(profile, pattern=pattern)
            with self.subTest(pattern=pattern):
                sample = simulate(target, variant, 91)
                self.assertEqual(sample, simulate(target, variant, 91))
                self.assertTrue(sample["injected"])
                self.assertEqual("".join(e["key"] for e in sample["events"] if e["kind"] == "down"),
                                 sample["typed"])
                self.assertEqual("".join(expected for expected, _ in sample["alignment"]), target)
                for edit in sample["injected"]:
                    position = edit["index"]
                    expected = edit["expected"]
                    self.assertEqual(expected, target[position:position + len(expected)])
                    self.assertEqual(expected == edit["observed"], edit["kind"] == "hold")

    def test_profile_ranges_are_disjoint(self):
        train, test = profiles(42, 64), profiles(51, 24, offset=2000, stress=True)
        self.assertTrue({profile.id for profile in train}.isdisjoint({profile.id for profile in test}))
        self.assertLessEqual(max(profile.severity for profile in train), min(profile.severity for profile in test))

    def test_held_key_repeat_events_keep_the_press_open(self):
        profile = replace(profiles(3, 1)[0], difficult="a", severity=1, pattern="repeat")
        trial = simulate("a", profile, 91)
        self.assertEqual([event["kind"] for event in trial["events"]], ["down", "down", "up"])
        self.assertFalse(trial["events"][0]["repeat"])
        self.assertTrue(trial["events"][1]["repeat"])
