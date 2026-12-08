import unittest

from live_practice_metrics import paired_difference, summarize_pairs, target_word_share
from motor_v2_validate import MIN_PEOPLE


def attempt(words, *, target=None, probes=None, reward=None, updates=0, cer=.1, effective_wpm=20):
    text = " ".join(words)
    prompt = {"text": text, "practice_words": words}
    if probes is not None:
        prompt["text"] = f"{probes} {text} {probes}"
        second = len(probes) + len(text) + 2
        prompt["spans"] = [[0, len(probes)], [second, second + len(probes)]]
    if target:
        prompt.update(target=target, intensity=50)
    return {
        "issued": prompt,
        "metrics": {"cer": cer, "effective_wpm": effective_wpm},
        "adaptive_reward": None if reward is None else {"value": reward, "target_gain": 0},
        "adaptive_evidence": {"samples": {"gap:th": [10, 20]}},
        "updates": updates,
    }


class PairedPracticeMetricsTests(unittest.TestCase):
    def test_intended_exposure_distinguishes_repeat_and_insertion_targets(self):
        self.assertEqual(target_word_share("repeat:l", ["label", "ball"]), .5)
        self.assertEqual(target_word_share("insert:h:at", ["late", "hat"]), 1)
        self.assertEqual(target_word_share("gap:at", ["a", "t"]), 0)
        self.assertEqual(target_word_share("hold:l", ["label", "ball"]), 1)

    def test_matched_probes_measure_reward_and_training_dose_separately(self):
        untargeted = attempt(["easy", "words"])
        focused = attempt(["this", "was"], target="gap:th", probes="then that", reward=.1, updates=1)
        general = attempt(["any", "day"], target="gap:th", probes="then that", reward=0, updates=1)
        untargeted["physical"] = {"keydowns": 10, "bounce_filtered": 1}
        focused["physical"] = {"keydowns": 15, "bounce_filtered": 2}
        pair = {"profile": "one", "cohort": "impairment",
                "adaptive": [untargeted, focused], "general": [untargeted, general]}
        report = summarize_pairs([pair])["by_cohort"]["impairment"]

        self.assertEqual(report["first_targeted_round"]["median"], 2)
        self.assertEqual(report["arms"]["adaptive"]["physical_event_counts"],
                         {"keydowns": 25, "bounce_filtered": 3})
        self.assertEqual(report["round_types"]["identical_prompt"], 1)
        self.assertEqual(report["round_types"]["same_assessment_words_different_practice"], 1)
        self.assertEqual(report["targeted_rounds"]["matched_assessment_rewards"]["both_valid"], 1)
        self.assertEqual(report["arms"]["general"]["stationary_reward"]["zero"], 1)
        differences = report["paired_differences_adaptive_minus_general"]
        self.assertEqual(differences["stationary_reward"]["difference"], .1)
        self.assertEqual(differences["target_word_share"]["difference"], .5)
        self.assertEqual(sum(report["consistency_checks"].values()), 0)

    def test_skips_missing_rewards_and_flags_broken_matching_and_updates(self):
        focused = attempt(["this", "was"], target="gap:th", probes="then that", updates=1)
        general = attempt(["any", "day"], target="gap:th", probes="other words")
        pair = {"profile": "one", "cohort": "impairment", "adaptive": [focused], "general": [general]}
        report = summarize_pairs([pair])["pooled"]

        self.assertEqual(report["arms"]["adaptive"]["reward_skipped"], 1)
        self.assertIsNone(report["paired_differences_adaptive_minus_general"]["stationary_reward"]["difference"])
        self.assertEqual(report["consistency_checks"]["unmatched_target_rounds"], 1)
        self.assertEqual(report["consistency_checks"]["model_update_mismatches"], 1)

    def test_pair_means_treat_profiles_as_units_and_small_samples_skip_intervals(self):
        small = paired_difference([[1, 1, 1], [0]], seed=7)
        self.assertEqual(small, {"profiles": 2, "rounds": 4, "difference": .5, "ci95": None})
        equal = paired_difference([[1]] * MIN_PEOPLE, seed=7)
        self.assertEqual(equal["ci95"], [1, 1])

    def test_disallows_unequal_rounds_within_a_pair(self):
        pair = {"profile": "one", "cohort": "impairment", "adaptive": [attempt(["one"])], "general": []}
        with self.assertRaises(ValueError):
            summarize_pairs([pair])


if __name__ == "__main__":
    unittest.main()
