import unittest

from practice import build_profile, pooled_practice, practice_stats, recommend, text_evidence, timing_evidence


def event(kind, key, ms, repeat=False):
    return {"kind": kind, "key": key, "ms": ms, "repeat": repeat}


class PracticeTests(unittest.TestCase):
    def test_partial_attempt_excludes_unreached_letters(self):
        exposure, errors = text_evidence("red kite flew", "reb")
        self.assertEqual(exposure, {"r": 1, "e": 1, "d": 1, "re": 1, "ed": 1})
        self.assertEqual({key: n for key, n in errors.items() if n}, {"d": 1, "ed": 1})

    def test_transition_exposure_and_error_share_an_adjacent_opportunity(self):
        exposure, errors = text_evidence("ab cd", "ba cd")
        self.assertEqual(exposure["ab"], 1)
        self.assertNotIn("bc", exposure)
        self.assertEqual((errors["a"], errors["b"], errors["ab"]), (1, 1, 1))

    def test_suppressed_repeat_keeps_per_key_evidence_and_resets_at_boundary(self):
        events = [event("down", "a", 0), event("down", "b", 70), event("down", "b", 430, True),
                  event("down", "b", 500, True), event("up", "b", 510), event("boundary", "blur", 510),
                  event("down", "c", 630), event("down", "c", 700), event("up", "c", 800)]
        result = timing_evidence(events)
        self.assertEqual(result["timings"], {"ab": [70, 1], "cc": [70, 1]})
        self.assertEqual(result["repeat_keys"]["b"], [1, 1])
        self.assertEqual(result["repeat_keys"]["c"], [0, 2])
        self.assertIsNone(result["pace"])

    def test_unsupported_input_is_excluded(self):
        for kind in ("paste", "composition"):
            self.assertIsNone(practice_stats("red", "red", [event("boundary", kind, 1)], 0))

    def test_personalization_shrinks_sparse_feature_estimate(self):
        one = {"phrase_id": 0, "practice": practice_stats("xyz", "xaz", [], 0)}
        first = build_profile([one])
        repeated = build_profile([one] * 8)
        pooled = pooled_practice()["error_rates"]["letter"]
        self.assertLess(pooled, first.rate("y"))
        self.assertLess(first.rate("y"), repeated.rate("y"))
        self.assertEqual(repeated.rate("j"), repeated.rates["letter"])

    def test_slow_typist_selects_a_shorter_prompt_than_weak_key_policy(self):
        events = [event("down", key, 600 * i) for i, key in enumerate("qsqszqsz")]
        trouble = practice_stats("zzzzzzzz", "qqqqqqqq", events, 3)
        eligible = ("a red kite", "z" * 36)
        history = [{"phrase_id": i, "practice": trouble} for i in (4, 3, 2)]
        self.assertEqual(recommend(history, "fixed", prompts=eligible)["id"], 1)
        self.assertEqual(recommend(history, "weak", prompts=eligible)["id"], 1)
        fast = recommend(history, "adaptive", prompts=eligible)
        self.assertEqual(fast["id"], 0)
        self.assertEqual(fast["estimated_seconds"], 5.4)

    def test_capitalization_signal_and_case_insensitive_avoid(self):
        history = [{"phrase_id": i, "practice": practice_stats("Mira", "mira", [], 0)} for i in (4, 3, 2)]
        prompts = ("mira", "Mira")
        result = recommend(history, "adaptive", prompts=prompts)
        self.assertEqual(result["text"], "Mira")
        self.assertIn("capital letters", result["reason"])
        self.assertIsNone(recommend(history, "adaptive", avoid="m", prompts=prompts))

    def test_personal_transition_delay_changes_equal_length_choice(self):
        events = [event("down", key, time)
                  for key, time in zip("qabcde", (0, 100, 600, 700, 800, 900))]
        stats = practice_stats("qabcde", "qabcde", events, 0)
        history = [{"phrase_id": i, "practice": stats} for i in (3, 4, 5)]
        result = recommend(history, "adaptive", prompts=("xy", "ab"))
        self.assertEqual(result["text"], "ab")
        self.assertIn("key transitions", result["reason"])

    def test_old_attempts_stay_readable_and_preserve_prompt_rotation(self):
        history = [{"phrase_id": i, "stats": {}} for i in (2, 1)]
        recommendation = recommend(history, "adaptive")
        self.assertEqual(recommendation["id"], 3)
        self.assertEqual(recommendation["reason"], "Calibration")
        self.assertIsNone(recommendation["estimated_seconds"])


if __name__ == "__main__":
    unittest.main()
