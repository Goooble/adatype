"""Evaluate conservative personalization on the frozen motor-first splits."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from math import log
import re

import numpy as np

from motor_correction import candidates, legacy, profile_rows, ranker, score_trial, update
from motor_evaluate import read_verified
from motor_timing import OUTPUT
from typing_model import align, correction, frequency, language_counts, research_artifacts

VALID_WORD = re.compile(r"[A-Za-z]{2,24}")
WEEK5 = OUTPUT.parent / "week5"


def load(name):
    return json.loads((OUTPUT / name).read_text())


def usable(word):
    return VALID_WORD.fullmatch(word) is not None


def alignment_edits(target, observed):
    return Counter((a, b) for a, b in align(target, observed)[1] if a != b)


def calibration(rows):
    historical = Counter(), Counter()
    submitted = Counter()
    for row in rows:
        for word in row["words"]:
            update(word["target"], word["initial"], *historical)
        # Match the app profile's phrase alignments on submitted, unassisted attempts.
        submitted.update(alignment_edits(row["target"], " ".join(w["final"] for w in row["words"])))
    return historical, submitted


def frozen_rankers(bundle, personal=None):
    counts = Counter(bundle["exposures"])
    edits = Counter({(a, b): n for a, b, n in bundle["edits"]})
    language = language_counts(bundle["train_prompt_language"])
    return ranker(counts, edits, language, personal)


def prior_automatic(word, previous, learned):
    priors = research_artifacts()
    proposal = correction(word, previous, learned, language=priors.get("language"), population=priors.get("edits"))
    if proposal and proposal["automatic"] and proposal["margin"] >= priors.get("margin", .18):
        return proposal["replacement"]
    return word


def diagnostic(manifest, bundle):
    """Summarize why the audited ranker misses words. This reads validation only."""
    counts, blockers, families = Counter(), Counter(), defaultdict(Counter)
    pooled = frozen_rankers(bundle)
    for group in profile_rows(read_verified("validation", manifest)):
        past = group[:manifest["calibration_trials"]]
        historical, submitted = calibration(past)
        personalized = frozen_rankers(bundle, historical)
        counts["profiles"] += 1
        counts["profiles_with_pre_repair_errors"] += bool(historical[1])
        counts["profiles_with_submitted_errors"] += bool(submitted)
        for trial in group[len(past):]:
            previous = ""
            for i, entry in enumerate(trial["words"]):
                word, target = entry["initial"], entry["target"]
                pool, p_margin = pooled(word, previous)
                person, u_margin = personalized(word, previous)
                baseline = legacy(word, previous)
                previous = word
                pool = pool if p_margin >= bundle["thresholds"]["pooled"] else word
                person = person if u_margin >= bundle["thresholds"]["personalized"] else word
                counts["words"] += 1
                if i == len(trial["words"]) - 1:
                    counts["wrong_final_words"] += word != target
                else:
                    counts["wrong_nonfinal_words"] += word != target
                if word == target:
                    for name, changed in (("pooled", pool), ("personalized", person), ("legacy", baseline)):
                        counts[name + "_false"] += changed != word
                    continue
                counts["wrong_words"] += 1
                family = families[trial["family"]]
                family["wrong"] += 1
                for name, changed in (("pooled", pool), ("personalized", person), ("legacy", baseline)):
                    family[name + "_correct"] += changed == target
                    counts[name + "_wrong_replacements"] += changed not in (word, target)
                evidence = alignment_edits(target, word)
                counts["wrong_with_matching_submitted_edit"] += bool(submitted.keys() & evidence.keys())
                counts["wrong_with_twice_seen_submitted_edit"] += any(submitted[pair] >= 2 for pair in evidence)
                counts["wrong_with_matching_pre_repair_edit"] += bool(historical[1].keys() &
                                                                     alignment_edits(target.lower(), word.lower()).keys())
                counts["personalization_rescues"] += person == target and pool != target
                counts["personalization_regressions"] += person != target and pool == target
                if word.lower() == target.lower():
                    why = "case_only"
                elif not usable(word):
                    why = "observed_word_ineligible"
                elif frequency(word.lower()) >= 4:
                    why = "known_word_gate"
                elif target.lower() not in candidates(word.lower()):
                    why = "true_word_missing_from_candidates"
                elif pool == target:
                    why = "corrected_by_pooled"
                else:
                    why = "ranking_margin_or_case"
                blockers[why] += 1
    return {"counts": counts, "first_pooled_blocker": blockers, "by_family": families}


def collapse_long_runs(word):
    """Only shrink one ASCII-letter run of three or more characters."""
    for run in re.finditer(r"([a-z])\1{2,}", word):
        for size in (1, 2):
            yield word[:run.start()] + run.group(1) * size + word[run.end():]


def match_case(word, option):
    return option.upper() if word.isupper() else option.capitalize() if word.istitle() else option


class MotorCorrection:
    """Legacy geometry, motor-first edit counts, and a bounded repeat candidate rule."""

    def __init__(self, bundle):
        self.population = Counter({(a, b): n for a, b, n in bundle["edits"]})
        self.language = language_counts(bundle["train_prompt_language"])

    def geometry(self, word, previous, learned=None, motor_prior=True):
        proposal = correction(word, previous, learned, language=self.language,
                              population=self.population if motor_prior else None)
        return proposal["replacement"] if proposal and proposal["automatic"] else word

    @lru_cache(maxsize=8192)
    def pooled(self, word, previous, variant):
        original = self.geometry(word, previous, motor_prior=variant != "geometry")
        if original != word or variant != "motor_runs" or not usable(word) or frequency(word.lower()) >= 2.5:
            return original
        scores = sorted(
            ((.9 * frequency(candidate) + .25 * log(1 + self.language[1][previous.lower(), candidate]), candidate)
             for candidate in set(collapse_long_runs(word.lower())) if frequency(candidate) >= 3.0),
            reverse=True,
        )
        if scores and (len(scores) == 1 or scores[0][0] - scores[1][0] >= .7):
            return match_case(word, scores[0][1])
        return word

    def personalize(self, word, previous, pooled, learned, variant):
        if pooled != word or not learned or not usable(word):
            return pooled
        proposed = self.geometry(word, previous, learned, motor_prior=variant != "geometry")
        if proposed != word and alignment_edits(proposed.lower(), word.lower()).keys() & learned.keys():
            return proposed
        return pooled


def supported_edits(submitted, population, minimum):
    """Require both observed personal evidence and motor-first training support."""
    collapsed = Counter()
    for (target, observed), count in submitted.items():
        if target.lower() != observed.lower():
            collapsed[target.lower(), observed.lower()] += count
    return Counter({pair: n for pair, n in collapsed.items() if n >= minimum and population[pair]})


def filter_repeats(row):
    return row | {"words": [
        item | {"initial": item["filtered"], "final": item["target"] if item["repair_actions"] else item["filtered"]}
        for item in row["words"]
    ]}


def compare_methods(split, manifest, bundle, config=None, repeat_filtered=False, independent_score=None):
    motor = MotorCorrection(bundle)
    historical_pool = frozen_rankers(bundle)
    variants = (config["pooled"],) if config else ("geometry", "motor_geometry", "motor_runs")
    supports = (config["personal_minimum"],) if config else (1, 2)
    totals, profiles = defaultdict(Counter), defaultdict(lambda: defaultdict(Counter))
    nonstress = defaultdict(Counter)
    for group in profile_rows(read_verified(split, manifest)):
        if repeat_filtered:
            group = [filter_repeats(row) for row in group]
        calibration_size = manifest["calibration_trials"]
        historical, submitted = calibration(group[:calibration_size])
        historical_person = frozen_rankers(bundle, historical)
        # This deliberately uses the same submitted history for the new and live-style personal models.
        evidence = {minimum: supported_edits(submitted, motor.population, minimum) for minimum in supports}
        for row in group[calibration_size:]:
            guesses = defaultdict(list)
            previous = ""
            eligible = 0
            wrong = 0
            for i, entry in enumerate(row["words"]):
                word, goal = entry["initial"], entry["target"]
                methods = {
                    "off": word, "legacy": word, "legacy_profile": word,
                    "frozen_pooled": word, "frozen_personalized": word,
                }
                for variant in variants:
                    methods[variant] = word
                    for minimum in supports:
                        methods[f"{variant}_personal_{minimum}"] = word
                if i + 1 < len(row["words"]):
                    # A nonempty observed token ended by a space is an opportunity. Short tokens
                    # stay in the recall/false-change denominators, even if the app abstains.
                    eligible += bool(word)
                    wrong += bool(word) and word != goal
                    if usable(word):
                        methods["legacy"] = legacy(word, previous)
                        methods["legacy_profile"] = (
                            prior_automatic(word, previous, submitted) if submitted else methods["legacy"]
                        )
                        for name, predict, kind in (("frozen_pooled", historical_pool, "pooled"),
                                                    ("frozen_personalized", historical_person, "personalized")):
                            candidate, margin = predict(word, previous)
                            if margin >= bundle["thresholds"][kind]:
                                methods[name] = candidate
                        for variant in variants:
                            pooled = motor.pooled(word, previous, variant)
                            methods[variant] = pooled
                            for minimum in supports:
                                methods[f"{variant}_personal_{minimum}"] = motor.personalize(
                                    word, previous, pooled, evidence[minimum], variant,
                                )
                for name, predicted in methods.items():
                    guesses[name].append(predicted)
                if word:
                    previous = word
            cached = {}
            for name, predicted in guesses.items():
                edits = tuple(predicted)
                if edits not in cached:
                    counts, _ = score_trial(row, edits)
                    if independent_score:
                        checked = independent_score(row, edits)
                        assert all(counts[key] == checked[key] for key in counts)
                    counts.update(trials=1, eligible=eligible, eligible_wrong=wrong)
                    cached[edits] = counts
                counts = cached[edits]
                totals[name].update(counts)
                profiles[row["profile"]][name].update(counts)
                if split == "test" and row["rate"] < .10:
                    nonstress[name].update(counts)
    return {
        "metrics": {name: describe(counts) for name, counts in totals.items()},
        "nonstress": {name: describe(counts) for name, counts in nonstress.items()},
    }, profiles


def describe(counts):
    return {
        "trials": counts["trials"],
        "changes": counts["changes"],
        "correct_changes": counts["correct_changes"],
        "false_changes": counts["false_changes"],
        "wrong_replacements": counts["wrong_replacements"],
        "eligible_words": counts["eligible"],
        "eligible_wrong_words": counts["eligible_wrong"],
        "characters": counts["characters"],
        "final_errors": counts["final_errors"],
        "manual_actions": counts["manual_actions"],
        "precision": counts["correct_changes"] / counts["changes"] if counts["changes"] else None,
        "recall": counts["correct_changes"] / counts["eligible_wrong"] if counts["eligible_wrong"] else None,
        "false_per_100_correct_words": 100 * counts["false_changes"] /
        (counts["eligible"] - counts["eligible_wrong"]),
        "final_cer": counts["final_errors"] / counts["characters"],
        "manual_per_trial": counts["manual_actions"] / counts["trials"],
    }


def choose_on_validation(metrics):
    """Select the pooled rule and then a personal evidence threshold on validation."""
    def acceptable(row):
        return (row["false_per_100_correct_words"] <= .10 and
                (row["precision"] or 0) >= (metrics["legacy_profile"]["precision"] or 0) - .02)

    def utility(row):
        return row["final_cer"], row["manual_per_trial"]

    variants = ("geometry", "motor_geometry", "motor_runs")
    viable = [variant for variant in variants if acceptable(metrics[variant])]
    pooled = min(viable, key=lambda variant: utility(metrics[variant])) if viable else "geometry"
    eligible = [n for n in (2, 1) if acceptable(metrics[f"{pooled}_personal_{n}"])]
    personal = min(eligible, key=lambda n: utility(metrics[f"{pooled}_personal_{n}"])) if eligible else 2
    return {
        "pooled": pooled, "personal_minimum": personal,
        "pooled_met_validation_guard": bool(viable), "personal_met_validation_guard": bool(eligible),
    }


def paired_bootstrap(profiles, candidate, baseline, key, denominator, seed=42):
    """Resample whole profiles and recompute the two ratios on each shared sample."""
    values = np.asarray([
        [methods[baseline][key], methods[candidate][key], methods[baseline][denominator]]
        for methods in profiles.values()
    ])
    rng = np.random.default_rng(seed)
    samples = rng.integers(0, len(values), size=(5000, len(values)))
    before, after, weight = values[samples].sum(axis=1).T
    return np.percentile((before - after) / weight, [2.5, 97.5]).tolist()


def promotion_checks(results, candidate):
    """Set minimum gains and precision limits before opening the test split."""
    primary = results["repeat_off"]
    candidate_off = primary["metrics"][candidate]
    pooled_off = primary["metrics"][results["config"]["pooled"]]
    legacy_off = primary["metrics"]["legacy_profile"]
    candidate_on = results["repeat_on"]["metrics"][candidate]
    legacy_on = results["repeat_on"]["metrics"]["legacy_profile"]
    intervals = primary["improvement_vs_legacy_profile_95_ci"]
    return {
        "cer_down_at_least_0_10_percentage_points": legacy_off["final_cer"] - candidate_off["final_cer"] >= .001,
        "manual_actions_down_at_least_10_percent": candidate_off["manual_per_trial"] <= .90 * legacy_off["manual_per_trial"],
        "both_paired_intervals_favor_candidate": all(low > 0 for low, _ in intervals.values()),
        "precision_within_2_percentage_points": (candidate_off["precision"] or 0) >= (legacy_off["precision"] or 0) - .02,
        "false_changes_at_most_0_10_per_100_correct_words": candidate_off["false_per_100_correct_words"] <= .10,
        "personalization_adds_value_over_pooled": (
            candidate_off["final_errors"] < pooled_off["final_errors"] and
            candidate_off["manual_actions"] <= pooled_off["manual_actions"] and
            candidate_off["false_changes"] <= pooled_off["false_changes"]
        ),
        "no_worse_with_repeat_filter": (
            candidate_on["final_cer"] <= legacy_on["final_cer"] and
            candidate_on["manual_per_trial"] <= legacy_on["manual_per_trial"]
        ),
    }


def write_result(file, result):
    WEEK5.mkdir(parents=True, exist_ok=True)
    output = WEEK5 / file
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    temporary.replace(output)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("diagnose", "select", "test"))
    parser.add_argument("--verify-scores", action="store_true", help="Cross-check counts with the independent scorer")
    args = parser.parse_args()
    manifest = load("simulation-manifest.json")
    bundle = load("correction-model.json")
    independent_score = None
    if args.verify_scores:
        from verify_motor_first import score as independent_score
    if args.stage == "diagnose":
        write_result("diagnosis.json", diagnostic(manifest, bundle))
    elif args.stage == "select":
        scores, _ = compare_methods("validation", manifest, bundle, independent_score=independent_score)
        config = choose_on_validation(scores["metrics"])
        write_result("selection.json", {"config": config, "validation": scores["metrics"]})
        print(config)
    else:
        selection = (WEEK5 / "selection.json").read_bytes()
        config = json.loads(selection)["config"]
        candidate = f"{config['pooled']}_personal_{config['personal_minimum']}"
        result = {"config": config, "candidate": candidate, "selection_sha256": sha256(selection).hexdigest()}
        for label, filtered in (("repeat_off", False), ("repeat_on", True)):
            scores, profiles = compare_methods("test", manifest, bundle, config,
                                               repeat_filtered=filtered, independent_score=independent_score)
            result[label] = scores | {
                "improvement_vs_legacy_profile_95_ci": {
                    "final_cer": paired_bootstrap(profiles, candidate, "legacy_profile", "final_errors", "characters"),
                    "manual_per_trial": paired_bootstrap(profiles, candidate, "legacy_profile", "manual_actions", "trials"),
                },
            }
        result["promotion_checks"] = promotion_checks(result, candidate)
        write_result("test.json", result)


if __name__ == "__main__":
    main()
