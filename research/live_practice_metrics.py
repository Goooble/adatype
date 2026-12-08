"""Paired summaries of the live practice API under a stationary simulator."""
from collections import Counter, defaultdict
from random import Random
from statistics import fmean, median, quantiles

from adaptive_practice import observation
from motor_v2_validate import BOOTSTRAPS, MIN_PEOPLE, SEED

ARMS = ("adaptive", "general")
SCORES = ("cer", "effective_wpm")


def target_word_share(target, words):
    """Check exposure independently of the production vocabulary index."""
    kind, key = target.split(":", 1)
    if kind == "insert":
        _, key = key.split(":", 1)
    if kind == "repeat":
        hits = sum(any(glyph == key and word[i-1:i] != key and word[i+1:i+2] != key
                       for i, glyph in enumerate(word)) for word in words)
    else:
        hits = sum(key in word for word in words)
    return hits / len(words) if words else None


def probes(prompt):
    spans = prompt.get("spans", [])
    if len(spans) != 2:
        return None
    text = prompt["text"]
    first, second = spans
    if not 0 <= first[0] < first[1] <= second[0] < second[1] <= len(text):
        return None
    before, after = text[slice(*first)], text[slice(*second)]
    return before if before == after else None


def arm_summary(panels):
    rows = [row for panel in panels for row in panel]
    targeted = [row for row in rows if row["issued"].get("target")]
    rewards = [row["adaptive_reward"]["value"] for row in targeted if row.get("adaptive_reward") is not None]
    updates = [panel[-1].get("updates") for panel in panels if panel]
    directions = Counter("positive" if value > 0 else "negative" if value < 0 else "zero"
                         for value in rewards)
    physical = Counter()
    for row in rows:
        physical.update(row.get("physical", {}))
    return {
        "attempts": len(rows),
        "usable_traces": sum(bool(row.get("adaptive_evidence")) for row in rows),
        "physical_event_counts": dict(sorted(physical.items())),
        "matched_target_attempts": len(targeted),
        "reward_eligible": len(rewards),
        "reward_skipped": len(targeted) - len(rewards),
        "stationary_reward": {
            "mean": fmean(rewards) if rewards else None,
            **{direction: directions[direction] for direction in ("negative", "zero", "positive")},
        },
        "persisted_model_updates": sum(updates) if updates and all(n is not None for n in updates) else None,
        "mean_scores_on_issued_prompts": {
            key: fmean(fmean(row["metrics"][key] for row in panel) for panel in panels if panel)
            if rows else None
            for key in SCORES
        },
    }


def paired_difference(differences, seed, *, bootstrap_draws=BOOTSTRAPS):
    """Reduce each complete pair to a profile mean before resampling profiles."""
    values = [fmean(series) for series in differences if series]
    interval = None
    if len(values) >= MIN_PEOPLE:
        rng = Random(seed)
        draws = [fmean(rng.choices(values, k=len(values))) for _ in range(bootstrap_draws)]
        percentiles = quantiles(draws, n=40, method="inclusive")
        interval = [percentiles[0], percentiles[-1]]
    return {"profiles": len(values), "rounds": sum(map(len, differences)),
            "difference": fmean(values) if values else None, "ci95": interval}


def summarize_panels(pairs, seed):
    first_targets = []
    target_profiles, selection_counts, rounds = Counter(), Counter(), Counter()
    checks, paired_rewards = Counter(), Counter()
    dose = {arm: [] for arm in ARMS}
    differences = defaultdict(list)
    target_observations = Counter()

    for pair in pairs:
        sums = defaultdict(list)
        targets = set()
        for turn, (adaptive, general) in enumerate(zip(pair["adaptive"], pair["general"], strict=True), 1):
            issued = adaptive["issued"]
            comparator = general["issued"]
            target = issued.get("target")
            probe = probes(issued)
            matched_probes = probe is not None and probe == probes(comparator) and comparator.get("target") == target
            if issued["text"] == comparator["text"]:
                rounds["identical_prompt"] += 1
            elif matched_probes:
                rounds["same_assessment_words_different_practice"] += 1
            else:
                rounds["different_or_unmatched_prompt"] += 1
            for key in SCORES:
                sums[key].append(adaptive["metrics"][key] - general["metrics"][key])
            if not target:
                checks["different_general_round_prompts"] += issued["text"] != comparator["text"]
                continue
            if not targets:
                first_targets.append(turn)
            targets.add(target)
            selection_counts[target, issued["intensity"]] += 1
            checks["unmatched_target_rounds"] += not matched_probes
            shares = [target_word_share(target, row["issued"]["practice_words"]) for row in (adaptive, general)]
            for arm, share, row in zip(ARMS, shares, (adaptive, general), strict=True):
                if share is not None:
                    dose[arm].append(share)
                evidence = row.get("adaptive_evidence")
                if evidence:
                    n, _ = observation(evidence, target)
                    target_observations[arm] += n
            checks["adaptive_dose_mismatches"] += shares[0] != issued["intensity"] / 100
            if shares[0] is not None and shares[1] is not None:
                sums["target_word_share"].append(shares[0] - shares[1])
            if matched_probes:
                adaptive_reward, general_reward = adaptive.get("adaptive_reward"), general.get("adaptive_reward")
                sums["reward_availability"].append(int(adaptive_reward is not None) - int(general_reward is not None))
                if adaptive_reward is not None and general_reward is not None:
                    paired_rewards["both_valid"] += 1
                    sums["stationary_reward"].append(adaptive_reward["value"] - general_reward["value"])
                    sums["target_gain"].append(adaptive_reward["target_gain"] - general_reward["target_gain"])
                elif adaptive_reward is not None:
                    paired_rewards["adaptive_only"] += 1
                elif general_reward is not None:
                    paired_rewards["general_only"] += 1
                else:
                    paired_rewards["neither_valid"] += 1
        target_profiles.update(targets)
        for metric, values in sums.items():
            differences[metric].append(values)
        for arm in ARMS:
            previous = 0
            for row in pair[arm]:
                did_reward = row.get("adaptive_reward") is not None
                checks["untargeted_rewards"] += did_reward and not row["issued"].get("target")
                updates = row.get("updates")
                if updates is not None and previous is not None:
                    checks["model_update_mismatches"] += updates - previous != int(did_reward)
                previous = updates

    return {
        "profiles": len(pairs),
        "profiles_with_target": len(first_targets),
        "first_targeted_round": {
            "median": median(first_targets) if first_targets else None,
            "minimum": min(first_targets) if first_targets else None,
            "maximum": max(first_targets) if first_targets else None,
        },
        "round_types": {key: rounds[key] for key in ("identical_prompt", "same_assessment_words_different_practice",
                                                     "different_or_unmatched_prompt")},
        "arms": {arm: arm_summary([pair[arm] for pair in pairs]) for arm in ARMS},
        "selected_actions": [
            {"target": target, "intensity": intensity, "attempts": count, "profiles_for_target": target_profiles[target]}
            for (target, intensity), count in sorted(selection_counts.items())
        ],
        "targeted_rounds": {
            "mean_target_word_share": {arm: fmean(values) if values else None for arm, values in dose.items()},
            "target_observations_on_full_prompt": {arm: target_observations[arm] for arm in ARMS},
            "matched_assessment_rewards": {key: paired_rewards[key] for key in ("both_valid", "adaptive_only",
                                                                                 "general_only", "neither_valid")},
        },
        "paired_differences_adaptive_minus_general": {
            key: paired_difference(differences[key], seed) for key in (
                *SCORES, "target_word_share", "reward_availability", "stationary_reward", "target_gain")
        },
        "consistency_checks": {key: checks[key] for key in ("different_general_round_prompts",
                                                            "unmatched_target_rounds", "adaptive_dose_mismatches",
                                                            "untargeted_rewards", "model_update_mismatches")},
    }


def summarize_pairs(pairs, *, seed=SEED):
    """Summarize through-pipeline measurements without attributing training gain."""
    groups = defaultdict(list)
    for pair in pairs:
        groups[pair["cohort"]].append(pair)
    return {
        "pooled": summarize_panels(pairs, seed),
        "by_cohort": {cohort: summarize_panels(profiles, seed) for cohort, profiles in sorted(groups.items())},
    }
