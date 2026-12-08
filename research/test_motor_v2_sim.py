from copy import deepcopy
import unittest

from motor_v2_sim import SCENARIOS, adjacent, generate, replay, verify


DONOR = {"person": "fixture", "blocks": [[[130, 50], [170, 67], [115, 44]]],
         "same_key": [4, 0, 75, 160], "rate": 0}


def downs(row):
    return [event for event in row["events"] if event["kind"] == "down"
            and event["code"] != "ShiftLeft"]


class PhysicalTyping(unittest.TestCase):
    def test_clean_replays_whitespace_punctuation_uppercase_rollover_and_zero_ud(self):
        target = 'LL ll  !? A1-aA "hi"'
        row = generate(target, DONOR | {"same_key": [0]}, 1, "clean")
        self.assertTrue(verify(row))
        self.assertEqual(row["raw_text"], target)
        self.assertEqual(replay(row["events"]), target)
        observed = downs(row)
        release = {event["stroke_id"]: event["ms"]
                   for event in row["events"] if event["kind"] == "up"}
        self.assertEqual(release[observed[0]["id"]], observed[1]["ms"])
        self.assertLess(observed[2]["ms"], release[observed[1]["id"]])
        self.assertEqual(observed[0]["code"], "KeyL")
        self.assertTrue(observed[0]["shift"])

    def test_later_case_uses_same_physical_key(self):
        row = generate("aAaA", DONOR | {"same_key": [21]}, 3, "clean")
        observed = downs(row)
        release = {event["stroke_id"]: event["ms"]
                   for event in row["events"] if event["kind"] == "up"}
        self.assertTrue(verify(row))
        self.assertEqual([event["shift"] for event in observed], [False, True, False, True])
        self.assertEqual([right["ms"] - release[left["id"]]
                          for left, right in zip(observed, observed[1:])], [21] * 3)

    def test_burst_is_three_distinct_physical_strokes_and_truth_is_separate(self):
        config = {"enriched_probability": 1, "burst_probability": 1}
        row = generate("z", DONOR | {"same_key": [8]}, 27, "enriched", config)
        self.assertTrue(verify(row))
        observed = downs(row)
        self.assertGreaterEqual(len(observed), 3)
        self.assertEqual(len({event["stroke_id"] for event in observed}), len(observed))
        self.assertTrue(all(not event["repeat"] for event in observed))
        self.assertEqual({label["kind"] for label in row["truth"]}, {"intentional", "bounce"})
        self.assertTrue(all(isinstance(event["shift"], bool) and "label" not in event and
                            "span" not in event and "phase" not in event for event in observed))

    def test_bounce_stress_scenarios_scale_one_shared_empirical_gap_distribution(self):
        donor = DONOR | {"same_key": [80]}
        config = {"bounce_probability": 1, "burst_probability": 0}
        for scenario, gap in (("bounce_fast", 20), ("bounce_overlap", 80),
                              ("bounce_slow", 160), ("key_invariant", 80)):
            for key in "az":
                with self.subTest(scenario=scenario, key=key):
                    row = generate(key, donor, 7, scenario, config)
                    self.assertTrue(verify(row))
                    release = next(event for event in row["events"] if event["kind"] == "up")
                    self.assertEqual(downs(row)[1]["ms"] - release["ms"], gap)

    def test_os_repeat_has_one_physical_press_and_separate_ticks(self):
        config = {"prolonged_probability": 1, "prolonged_hold_ms": [196, 196],
                  "repeat_delay_ms": 120, "repeat_period_ms": 30}
        row = generate("A", DONOR, 1, "os_repeat", config)
        observed = downs(row)
        self.assertTrue(verify(row))
        self.assertEqual([event["repeat"] for event in observed], [False, True, True, True])
        self.assertEqual([event["ms"] - observed[0]["ms"] for event in observed], [0, 120, 150, 180])
        self.assertEqual(len({event["stroke_id"] for event in observed}), 1)
        self.assertEqual(row["final_text"], "AAAA")
        self.assertEqual([label["kind"] for label in row["truth"]], ["intentional"] + ["held_repeat"] * 3)

    def test_repair_has_real_backspace_and_distinct_first_pass(self):
        donor = DONOR | {"rate": 1, "edits": {"substitution": [["a", "s"]]},
                         "repairs": [{"kind": "substitution", "removed": "s", "inserted": "a",
                                      "delay_ms": 209, "backspaces": 1}], "repair_rate": 1}
        row = generate("a", donor, 1)
        self.assertTrue(verify(row))
        self.assertEqual(row["first_text"], "s")
        self.assertEqual(row["final_text"], "a")
        self.assertEqual([event["key"] for event in downs(row)], ["s", "Backspace", "a"])
        self.assertEqual(downs(row)[1]["ms"] - downs(row)[0]["ms"], 209)
        self.assertEqual([label["phase"] for label in row["truth"]], ["typing", "repair", "repair"])

    def test_error_mechanisms_have_expected_text_and_spans(self):
        for kind, target, expected, observed, first in (
            ("insertion", "a", "", "x", "xa"),
            ("deletion", "a", "a", "", ""),
            ("transposition", "ab", "ab", "ba", "ba"),
            ("capitalization", "A", "A", "a", "a"),
            ("duplicate", "a", "a", "aa", "aa"),
        ):
            with self.subTest(kind=kind):
                donor = DONOR | {"rate": 1, "edits": {kind: [[expected, observed]]}}
                row = generate(target, donor, 4)
                self.assertTrue(verify(row))
                self.assertEqual(row["raw_text"], first)
                self.assertTrue(any(item["kind"] == kind for item in row["truth"]))

    def test_empirical_pooled_same_key_intervals_are_not_replaced_by_floor(self):
        donor = DONOR | {"same_key": [], "pooled": {"same_key": [0, 7.25, 91.5]}}
        row = generate("llllll", donor, 4, "clean")
        observed = downs(row)
        release = {event["stroke_id"]: event["ms"]
                   for event in row["events"] if event["kind"] == "up"}
        times = [right["ms"] - release[left["id"]] for left, right in zip(observed, observed[1:])]
        self.assertTrue(verify(row))
        self.assertEqual(row["fallbacks"], {"same_key_pooled": 5})
        self.assertTrue(set(times) <= {0, 7.25, 91.5})
        self.assertGreater(len(set(times)), 1)

    def test_generalized_substitutions_preserve_observed_adjacency_class(self):
        for observed, expected_adjacent in (("s", True), ("p", False)):
            donor = DONOR | {"rate": 1, "edits": {"substitution": [["a", observed]]}}
            row = generate("z", donor, 1)
            self.assertTrue(verify(row))
            self.assertNotEqual(row["raw_text"], "z")
            self.assertEqual(adjacent("z", row["raw_text"]), expected_adjacent)
            self.assertEqual(row["fallbacks"], {"substitution_geometry_proxy": 1})

    def test_varied_scenarios_are_deterministic_and_physically_valid(self):
        donor = DONOR | {"rate": .24, "cluster_rate": .35, "edits": {
            "duplicate": [["l", "ll"]], "deletion": [["a", ""]], "insertion": [["", "t"]],
            "transposition": [["aw", "wa"]], "capitalization": [["M", "m"]],
        }}
        for scenario in SCENARIOS:
            for seed in range(8):
                row = generate("MMA aAlLll aw 91.!!", donor, seed, scenario)
                self.assertTrue(verify(row), (scenario, seed))
                self.assertEqual(row, generate(row["target"], donor, seed, scenario))

    def test_invalid_stream_target_and_timing_are_rejected(self):
        row = generate("abc", DONOR, 1)
        damaged = deepcopy(row)
        damaged["events"].pop()
        with self.assertRaisesRegex(ValueError, "unreleased"):
            verify(damaged)
        with self.assertRaisesRegex(ValueError, "outside"):
            generate("Å", DONOR, 1)
        with self.assertRaisesRegex(ValueError, "timing blocks"):
            generate("a", DONOR | {"blocks": [[[130, 0]]]}, 1)
        empty = generate("", DONOR, 1)
        self.assertTrue(verify(empty))


if __name__ == "__main__":
    unittest.main()
