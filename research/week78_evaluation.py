"""Paired correction and exercise ablation on new, stationary motor-first scenarios."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from statistics import mean, median
from unittest.mock import patch

import numpy as np

from motor_correction import score_trial
from motor_simulator import FAMILIES, PROMPTS, simulate
from motor_timing import OUTPUT, split_for
import practice
from typing_model import align, correction, frequency, variants
from week5_correction import alignment_edits, filter_repeats, match_case, usable
from week6_followup import all_features, length_only, prompt_features, prompt_panels, seconds
from week6_practice import summarize_trial

CHECKPOINTS = (0, 3, 8, 16)
CALIBRATION = 3
ROUNDS = 10
POLICIES = (
    "fixed", "weak", "length", "adaptive", "without_pace", "without_transitions", "without_repeat",
)
SCENARIOS = {
    "development": ("validation", 18731),
    "evaluation": ("test", 78219),
}
VOCABULARY = {
    "development": (
        ("steward", "nurse", "porter", "carpenter"),
        ("baked bread at dawn", "packed flour before lunch", "counted cups beside the window",
         "helped carry vinegar to the top kitchen shelf"),
        ("rested by the hearth", "turned toward the clock", "watched snow settle on the roof",
         "waited quietly until the kettle had stopped rattling"),
    ),
    "evaluation": (
        ("sailor", "guard", "cook", "tailor"),
        ("tied rope at noon", "checked coats before dinner", "washed dishes beside the pantry",
         "helped move the jam jars onto the lowest shelf"),
        ("sat near the door", "looked past the stove", "heard birds call from the tall oak",
         "paused quietly until the last floorboard stopped creaking"),
    ),
}


def panels(scenario):
    subjects, rehearsal, probes = VOCABULARY[scenario]
    training = []
    for i, verb in enumerate(rehearsal):
        for j, subject in enumerate(subjects):
            for k, start in enumerate(("the", "our")):
                phrase = f"{start} {subject} {verb}"
                training.append(phrase.title() if (i + j + k) % 3 == 0 else phrase)
    held = [f"{['the', 'our'][j % 2]} {subject} {verb}" for i, verb in enumerate(probes)
            for j, subject in enumerate(subjects) if (i + j) % 2 == 0]
    held = [phrase.title() if i % 3 == 0 else phrase for i, phrase in enumerate(held)]
    return training, held


def verify_panels():
    prior = {p.casefold() for prompts in PROMPTS.values() for p in prompts}
    for scenario in SCENARIOS:
        prior.update(p.casefold() for panel in prompt_panels(scenario) for p in panel)
    for scenario in SCENARIOS:
        training, probes = panels(scenario)
        new = {p.casefold() for p in training + probes}
        assert len(new) == len(training) + len(probes) and new.isdisjoint(prior)
        prior.update(new)


def read_priors(path):
    raw = json.loads(path.read_text())
    words, bigrams = raw["language"]
    return (Counter(words), Counter({(a, b): count for a, b, count in bigrams})), Counter(
        {(a, b): count for a, b, count in raw["edits"]}
    ), raw.get("margin", .18)


@lru_cache(maxsize=4096)
def dictionary(word):
    """One edit, keep dictionary words, abstain on tied or close suggestions."""
    lower = word.lower()
    if frequency(lower) >= 2.5:
        return word
    candidates = sorted(((frequency(w), w) for w in set(variants(lower)) if frequency(w) >= 2.5), reverse=True)
    if candidates and (len(candidates) == 1 or candidates[0][0] - candidates[1][0] >= 1.1 / .9):
        return match_case(word, candidates[0][1])
    return word


def make_predictions(language, population, threshold):
    @lru_cache(maxsize=16384)
    def predict(method, word, previous, personal=()):
        proposal = correction(word, previous, Counter(dict(personal)), language=language,
                              population=population if method != "geometry" else None)
        if proposal and proposal["automatic"] and proposal["margin"] >= threshold:
            return proposal["replacement"]
        return word

    return predict


def word_edits(intended, observed):
    # A word swap counts as two edits in conventional word-level Levenshtein.
    return align(intended.split(), observed.split(), lambda a, b: 0 if a == b else len(a) or len(b))[0]


def final_text_and_physical_presses(row, guessed):
    final = " ".join(
        item["target"] if item["repair_actions"] else word
        for item, word in zip(row["words"], guessed, strict=True)
    )
    presses = sum(action == "down" and not repeat and not repair
                  for _, action, _, repeat, repair in row["events"])
    return final, presses


def correction_counts(row, guesses):
    counts, _ = score_trial(row, guesses)
    final, presses = final_text_and_physical_presses(row, guesses)
    counts.update(final_word_errors=word_edits(row["target"], final),
                  presses=presses + counts["manual_actions"], produced=len(final))
    return counts


def score_correction(row, predict, histories, filtered):
    if filtered:
        row = filter_repeats(row)
    words = [item["initial"] for item in row["words"]]
    guesses = {name: words.copy() for name in ("off", "dictionary", "geometry", "pooled")}
    guesses.update({str(checkpoint): words.copy() for checkpoint in histories})
    eligible_wrong, eligible_correct = 0, 0
    previous = ""
    for i, word in enumerate(words[:-1]):
        # The live app sends a completed, non-final ASCII word with length 2–24.
        if usable(word):
            wrong = word != row["words"][i]["target"]
            eligible_wrong += wrong
            eligible_correct += not wrong
            guesses["dictionary"][i] = dictionary(word)
            for name in ("geometry", "pooled"):
                guesses[name][i] = predict(name, word, previous)
            for checkpoint, counts in histories.items():
                guesses[str(checkpoint)][i] = predict("pooled", word, previous, counts)
        if word:
            previous = word
    scores = {}
    output = {}
    for name, prediction in guesses.items():
        key = tuple(prediction)
        if key not in scores:
            counts = correction_counts(row, key)
            counts.update(eligible_wrong=eligible_wrong, eligible_correct=eligible_correct, probes=1)
            scores[key] = counts
        output[name] = scores[key]
    return output


CORRECTION_METRICS = {
    "pre_repair_cer": ("assisted_before_repair_errors", "characters", 100),
    "final_cer": ("final_errors", "characters", 100),
    "wer": ("final_word_errors", "words", 100),
    "precision": ("correct_changes", "changes", 100),
    "recall": ("correct_changes", "eligible_wrong", 100),
    "false_modifications": ("false_changes", "eligible_correct", 100),
    "coverage": ("changes", "eligible", 100),
    "manual_per_100": ("manual_actions", "characters", 100),
    "kspc": ("presses", "produced", 1),
}


def describe_correction(counts):
    counts = counts.copy()
    counts["eligible"] = counts["eligible_correct"] + counts["eligible_wrong"]
    return {name: (scale * counts[numerator] / counts[denominator]) if counts[denominator] else None
            for name, (numerator, denominator, scale) in CORRECTION_METRICS.items()}


def paired_ratio(left, right, metrics):
    """Paired cluster bootstrap, keeping each donor's entire panel in one draw."""
    result = {}
    sample = np.random.default_rng(41902).integers(0, len(left), size=(5000, len(left)))
    for name, (numerator, denominator, scale) in metrics.items():
        a = np.array([[c[numerator], c[denominator]] for c in left])
        b = np.array([[c[numerator], c[denominator]] for c in right])
        a_draws = a[sample].sum(axis=1)
        b_draws = b[sample].sum(axis=1)
        valid = (a_draws[:, 1] > 0) & (b_draws[:, 1] > 0)
        if valid.any() and a[:, 1].sum() and b[:, 1].sum():
            a_valid, b_valid = a_draws[valid], b_draws[valid]
            diff = scale * (a_valid[:, 0] / a_valid[:, 1] - b_valid[:, 0] / b_valid[:, 1])
            result[name] = {
                "difference": scale * (a[:, 0].sum() / a[:, 1].sum() - b[:, 0].sum() / b[:, 1].sum()),
                "ci95": np.quantile(diff, [.025, .975]).tolist(),
            }
        else:
            result[name] = None
    return result


class ProfileAblation:
    """Mask one feature family before passing a profile to the unchanged live ranker."""

    def __init__(self, profile, arm):
        self.profile = profile
        self.arm = arm

    def __getattr__(self, key):
        return getattr(self.profile, key)

    @property
    def budget(self):
        if self.arm == "without_pace":
            return float("inf")
        if self.arm == "without_repeat":
            burden = min(.45, .20 * max(0, self.profile.variation - .55) + 2 * self.profile.repair_rate)
            return practice.DURATION_BUDGET_MS * (1 - burden)
        return self.profile.budget

    @property
    def observed_pace(self):
        return self.arm != "without_pace" and self.profile.observed_pace

    def rate(self, feature):
        kind = practice.feature_kind(feature)
        if ((self.arm == "without_transitions" and kind == "transition") or
                (self.arm == "without_repeat" and kind == "repeat")):
            return self.profile.rates[kind]
        return self.profile.rate(feature)

    def gap_excess(self, feature):
        return 0 if self.arm == "without_transitions" else self.profile.gap_excess(feature)


def recommend(history, arm, prompts):
    if len(history) < CALIBRATION:
        return practice.recommend(history, "fixed", prompts=prompts)["id"]
    if arm == "length":
        return length_only(history, prompts, practice.build_profile(history))
    if arm.startswith("without_"):
        profile = ProfileAblation(practice.build_profile(history), arm)
        with patch.object(practice, "build_profile", return_value=profile):
            return practice.recommend(history, "adaptive", prompts=prompts)["id"]
    return practice.recommend(history, arm, prompts=prompts)["id"]


PRACTICE_METRICS = {
    "mean_seconds": ("seconds", "attempts", 1),
    "mean_characters": ("characters", "attempts", 1),
    "ms_per_character": ("seconds", "characters", 1000),
    "over_ten_pct": ("over_ten", "attempts", 100),
    "manual_per_100": ("manual", "characters", 100),
    "weak_coverage": ("weak_coverage", "features", 100),
}


def select_sequence(arm, menu, trials, weak):
    history = []
    available = list(menu)
    totals = Counter()
    for index in range(CALIBRATION + ROUNDS):
        selected = recommend(history, arm, available)
        available[selected] = ""
        row, summary = trials[selected]
        history.insert(0, {"phrase_id": selected, "practice": summary})
        if index >= CALIBRATION:
            elapsed = seconds(row)
            features = prompt_features(row["target"])
            totals.update(seconds=elapsed, characters=len(row["target"]), attempts=1, over_ten=elapsed > 10,
                          manual=sum(word["repair_actions"] for word in row["words"]),
                          weak_coverage=sum(features[k] for k in weak), features=features.total())
    return totals


def learn_checkpoints(order, trials, filtered):
    histories, dosage = {0: ()}, {0: (0, 0)}
    learned = Counter()
    words = 0
    for i, index in enumerate(order[:max(CHECKPOINTS)], 1):
        row = trials[index][0]
        if filtered:
            row = filter_repeats(row)
        submitted = " ".join(w["final"] for w in row["words"])
        learned.update(alignment_edits(row["target"], submitted))
        words += len(row["words"])
        if i in CHECKPOINTS:
            histories[i] = tuple(sorted(learned.items()))
            dosage[i] = (words, learned.total())
    return histories, dosage


def evaluate(scenario, processed):
    verify_panels()
    partition, seed = SCENARIOS[scenario]
    bank_file = processed / "motor_first" / "mendeley.json"
    priors_file = processed / "runtime-priors.json"
    bank = json.loads(bank_file.read_text())["gaps"]["2000"]
    donors = [blocks for person, blocks in sorted(bank.items()) if split_for(person) == partition]
    Random(seed).shuffle(donors)
    training, panel = panels(scenario)
    predict = make_predictions(*read_priors(priors_file))
    modes = (False, True)
    policy_counts = defaultdict(list)
    correction = {mode: defaultdict(list) for mode in modes}
    doses = {mode: defaultdict(list) for mode in modes}
    weak_donors = 0
    family_counts = Counter()
    for i, blocks in enumerate(donors):
        family = FAMILIES[i % len(FAMILIES)]
        rate = (.02, .05, .10)[(i // len(FAMILIES)) % 3]
        repair = (0, .5, .9)[(i + i // 18) % 3]
        family_counts[family] += 1

        def trial(prompt, stream):
            row = simulate(prompt, blocks, family, rate, Random(f"{seed}:{i}:{stream}:{prompt}"), repair)
            return row, summarize_trial(row)

        practice_trials = [trial(prompt, "training") for prompt in training]
        probes = [trial(prompt, "probe") for prompt in panel]
        exposure, misses = Counter(), Counter()
        for row, summary in probes:
            counts, errors = all_features(row, summary)
            exposure.update(counts)
            misses.update(errors)
        weak = {key for key, n in exposure.items() if n >= 4 and misses[key] >= 2 and misses[key] / n >= .03}
        weak_donors += bool(weak)

        # Rotate the menu by donor and share its order with all arms.
        offset = i % len(training)
        menu = training[offset:] + training[:offset]
        trials = practice_trials[offset:] + practice_trials[:offset]
        for arm in POLICIES:
            policy_counts[arm].append(select_sequence(arm, menu, trials, weak))

        # The correction dose is an independent, predetermined trajectory on the training menu.
        for mode in modes:
            histories, dosage = learn_checkpoints(range(len(menu)), trials, mode)
            total = defaultdict(Counter)
            for step, dose in dosage.items():
                doses[mode][str(step)].append(dose)
            for row, _ in probes:
                for method, counts in score_correction(row, predict, histories, mode).items():
                    total[method].update(counts)
            for method, counts in total.items():
                correction[mode][method].append(counts)

    result = {
        "provenance": {
            "timing_donor_partition": partition, "scenario_seed": seed, "profiles": len(donors),
            "family_profiles": family_counts, "probe_prompts": len(panel), "menu_prompts": len(training),
            "calibration_prompts": CALIBRATION, "post_calibration_selections": ROUNDS,
            "timing_bank_sha256": sha256(bank_file.read_bytes()).hexdigest(),
            "runtime_priors_sha256": sha256(priors_file.read_bytes()).hexdigest(),
            "weak_feature_profiles": weak_donors,
        },
        "practice": {
            "metrics": {
                arm: {
                    name: scale * sum(c[numerator] for c in counts) / sum(c[denominator] for c in counts)
                    for name, (numerator, denominator, scale) in PRACTICE_METRICS.items()
                } for arm, counts in policy_counts.items()
            },
            "adaptive_minus": {arm: paired_ratio(policy_counts["adaptive"], counts, PRACTICE_METRICS)
                               for arm, counts in policy_counts.items() if arm != "adaptive"},
        },
        "correction": {},
    }
    compare = {k: CORRECTION_METRICS[k] for k in ("final_cer", "wer", "recall", "manual_per_100", "kspc")}
    for mode in modes:
        methods = correction[mode]
        sets = {name: sum(counts, Counter()) for name, counts in methods.items()}
        result["correction"]["repeat_on" if mode else "repeat_off"] = {
            "metrics": {name: describe_correction(counts) for name, counts in sets.items()},
            "counts": sets,
            "history": {name: {"median_intended_words": median(words for words, _ in values),
                               "median_aligned_edits": median(n for _, n in values),
                               "profiles_with_observed_edits": sum(n > 0 for _, n in values)}
                        for name, values in doses[mode].items()},
            "checkpoint_minus_pooled": {
                str(step): paired_ratio(methods[str(step)], methods["pooled"], compare) for step in CHECKPOINTS
            },
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=tuple(SCENARIOS))
    parser.add_argument("--processed-dir", type=Path, default=OUTPUT.parent)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT.parent / "week78")
    args = parser.parse_args()
    result = evaluate(args.scenario, args.processed_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / f"{args.scenario}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    temp.replace(path)
    print(path)


if __name__ == "__main__":
    main()
