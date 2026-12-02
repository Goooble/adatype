"""Research-only paired policy replay and matched probes on new motor-first scenarios."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import json
from random import Random
from statistics import mean

import numpy as np

from motor_correction import legacy, score_trial
from motor_simulator import FAMILIES, PROMPTS, simulate
from motor_timing import OUTPUT, split_for
from practice import build_profile, feature_kind, is_letter, recommend, text_evidence
from week5_correction import alignment_edits, prior_automatic, usable
from week6_practice import summarize_trial

CHECKPOINTS = (0, 3, 8, 16)
POLICIES = ("fixed", "weak", "length", "adaptive")
RESULTS = OUTPUT.parent / "week6_followup"
VOCABULARY = {
    "development": (
        ("finch", "rabbit", "horse", "squirrel"), ("rested", "looked", "jumped", "walked"),
        ("a shed", "the old barn", "our nearest fence post", "the edge of the vegetable patch"),
    ),
    "evaluation": (
        ("sparrow", "deer", "otter", "tortoise"), ("paused", "turned", "hid", "waited"),
        ("a rock", "the footbridge", "a dry bed of reeds", "the quiet end of the stream"),
    ),
}
CAP_WORDS = {
    "development": "ivy lucy maya eva iris zoe",
    "evaluation": "tess olga lily faye ada ruby",
}


def scenario_bank(scenario):
    bank = json.loads((OUTPUT / "mendeley.json").read_text())["gaps"]["2000"]
    partition = {"development": "validation", "evaluation": "test"}[scenario]
    donors = [blocks for person, blocks in sorted(bank.items()) if split_for(person) == partition]
    seed = {"development": 6331, "evaluation": 90217}[scenario]
    Random(seed).shuffle(donors)
    return seed, donors


def prompt_panels(scenario):
    names, verbs, sites = VOCABULARY[scenario]
    practice, probes = [], []
    for verb_index, verb in enumerate(verbs):
        for site_index, site in enumerate(sites):
            for variant in range(2):
                name = names[(verb_index + site_index + variant) % len(names)]
                prompt = f"the {name} {verb} by {site}"
                if (variant + site_index) % 2:
                    prompt = prompt.title()
                if variant == 0 and (verb_index + site_index) % 2 == 0:
                    probes.append(prompt)
                else:
                    practice.append(prompt)
    canon = [p.casefold() for p in practice + probes]
    assert len(canon) == len(set(canon))
    assert not set(canon) & {p.casefold() for source in PROMPTS.values() for p in source}
    return practice, probes


def seconds(row):
    return (row["elapsed_ms"] - row["physical"][0][0]) / 1000


def all_features(row, stats):
    before = " ".join(word["initial"] for word in row["words"])
    exposure, misses = text_evidence(row["target"], before)
    for key, (repeats, presses) in stats["repeat_keys"].items():
        exposure["repeat:" + key] = presses
        misses["repeat:" + key] = repeats
    return exposure, misses


def prompt_features(prompt):
    keys = Counter(key.lower() for key in prompt if is_letter(key))
    return keys + Counter(a.lower() + b.lower() for a, b in zip(prompt, prompt[1:])
                          if is_letter(a) and is_letter(b)) + Counter(
        {"repeat:" + key: n for key, n in keys.items()} | {"shift": sum(c.isupper() for c in prompt)}
    )


def paired(left, right):
    diff = np.asarray(left) - np.asarray(right)
    rng = np.random.default_rng(6942)
    draws = rng.choice(diff, (5000, len(diff))).mean(axis=1)
    return {"difference": float(diff.mean()), "ci95": np.percentile(draws, [2.5, 97.5]).tolist()}


def length_only(history, prompts, profile):
    """Same remaining menu, pace, burden-adjusted cap and round-robin tie break."""
    available = [i for i, prompt in enumerate(prompts) if prompt]
    elapsed = {i: profile.pace * (len(prompts[i]) - 1) for i in available}
    if profile.observed_pace:
        limit = 1.2 * max(profile.budget, min(elapsed.values()))
        available = [i for i in available if elapsed[i] <= limit]
    previous = history[0]["phrase_id"] if history else -1
    return min(available, key=lambda i: (elapsed[i], (i - previous - 1) % len(prompts)))


@lru_cache(maxsize=16384)
def personal_word(word, previous, counts):
    return prior_automatic(word, previous, Counter(dict(counts))) if counts else legacy(word, previous)


def lexical(row, learned, scored):
    words = [item["initial"] for item in row["words"]]
    enabled = [i for i, word in enumerate(words[:-1]) if usable(word)]
    total = Counter(correct_words=sum(words[i] == row["words"][i]["target"] for i in enabled),
                    wrong_words=sum(words[i] != row["words"][i]["target"] for i in enabled))
    guesses = {kind: words.copy() for kind in ("off", "pooled", "personal")}
    counts = tuple(sorted(learned.items()))
    previous = ""
    for i, word in enumerate(words[:-1]):
        if i in enabled:
            guesses["pooled"][i] = legacy(word, previous)
            guesses["personal"][i] = personal_word(word, previous, counts)
        if word:
            previous = word
    result = {}
    for kind, guess in guesses.items():
        key = tuple(guess)
        if key not in scored:
            scored[key] = score_trial(row, guess)[0] + total
        result[kind] = scored[key]
    return result


def describe_correction(counts):
    return {
        "precision": counts["correct_changes"] / counts["changes"] if counts["changes"] else None,
        "recall": counts["correct_changes"] / counts["wrong_words"] if counts["wrong_words"] else None,
        "changes": counts["changes"],
        "wrong_words": counts["wrong_words"],
        "false_changes": counts["false_changes"],
        "false_per_100": 100 * counts["false_changes"] / counts["correct_words"],
        "pre_repair_cer": counts["assisted_before_repair_errors"] / counts["characters"],
        "final_cer": counts["final_errors"] / counts["characters"],
        "manual_per_100_characters": 100 * counts["manual_actions"] / counts["characters"],
    }


def probe_checkpoint(history, learned, probes):
    profile = build_profile(history)
    delay, brier, opportunities = Counter(), Counter(), Counter()
    correction = defaultdict(Counter)
    for row, (exposure, misses), scored in probes:
        actual = seconds(row)
        predicted = profile.pace * (len(row["target"]) - 1) / 1000
        delay.update(count=1, absolute_error=abs(actual - predicted), bias=predicted - actual,
                     over10=actual > 10, estimated_within10=predicted <= 10,
                     missed10=actual > 10 >= predicted,
                     budget_over=actual > profile.budget / 1000,
                     predicted_fit=predicted <= profile.budget / 1000,
                     missed_budget=actual > profile.budget / 1000 >= predicted)
        if actual > 10 >= predicted:
            repair = row["repair_ms"] / 1000
            held = any(kind == "repeat" for _, kind, *_ in row["injected"])
            stamps = [stamp for stamp, _ in row["physical"]]
            ordinary_gaps = not repair and not held and len(stamps) > 1
            delay.update(repair_crosses_10=actual - repair <= 10,
                         still_over_10=actual - repair > 10,
                         residual=actual - predicted,
                         repair_seconds=repair,
                         with_held_repeat=held,
                         without_repair_or_hold=ordinary_gaps,
                         ordinary_mean_gap_exceeds_pace=ordinary_gaps and
                         (stamps[-1] - stamps[0]) / (len(stamps) - 1) > profile.pace)
        for key, n in exposure.items():
            kind = feature_kind(key)
            p = profile.rate(key)
            brier[kind] += n * p * p + misses[key] * (1 - 2 * p)
            opportunities[kind] += n
        for name, counts in lexical(row, learned, scored).items():
            correction[name].update(counts)
    return delay, brier, opportunities, correction


def evaluate(scenario):
    seed, donors = scenario_bank(scenario)
    menu, panel = prompt_panels(scenario)
    histories = {name: [] for name in POLICIES}
    checkpoints = defaultdict(list)
    weak_profiles = 0
    for index, blocks in enumerate(donors):
        family = FAMILIES[index % len(FAMILIES)]
        rate = (.02, .05, .10)[(index // 6) % 3]
        repair = (0, .5, .9)[(index + index // 18) % 3]

        def trial(prompt, stream):
            row = simulate(prompt, blocks, family, rate, Random(f"{seed}:{index}:{stream}:{prompt}"), repair)
            return row, summarize_trial(row)

        practice = [
            (row, summary, alignment_edits(row["target"], " ".join(w["final"] for w in row["words"])))
            for row, summary in (trial(prompt, "practice") for prompt in menu)
        ]
        probes = [(row, all_features(row, summary), {}) for row, summary in (trial(p, "probe") for p in panel)]
        exposure, misses = Counter(), Counter()
        for _, (n, errors), _ in probes:
            exposure.update(n)
            misses.update(errors)
        weak = {key for key, n in exposure.items() if n >= 4 and misses[key] >= 2 and misses[key] / n >= .03}
        weak_profiles += bool(weak)

        for policy in POLICIES:
            history, learned, totals = [], Counter(), Counter()
            remaining = menu.copy()
            for step in range(17):
                if step in CHECKPOINTS and policy == "adaptive":
                    checkpoints[step].append(probe_checkpoint(history, learned, probes))
                if step == 16:
                    break
                if policy == "length" and step >= 3:
                    selected = length_only(history, remaining, build_profile(history))
                else:
                    selected = recommend(history, "fixed" if step < 3 else policy, prompts=remaining)["id"]
                row, summary, edits = practice[selected]
                history.insert(0, {"phrase_id": selected, "practice": summary})
                learned.update(edits)
                remaining[selected] = ""
                if step < 3:
                    continue
                features = prompt_features(row["target"])
                totals.update(characters=len(row["target"]), duration=seconds(row), actions=sum(
                    w["repair_actions"] for w in row["words"]), weak_hits=sum(features[k] for k in weak),
                    feature_opportunities=features.total(), over10=seconds(row) > 10, prompts=1)
            histories[policy].append({
                "characters": totals["characters"] / totals["prompts"],
                "seconds": totals["duration"] / totals["prompts"],
                "ms_per_character": 1000 * totals["duration"] / totals["characters"],
                "manual_per_100_characters": 100 * totals["actions"] / totals["characters"],
                "weak_feature_coverage_pct": 100 * totals["weak_hits"] / totals["feature_opportunities"],
                "over10_pct": 100 * totals["over10"] / totals["prompts"],
            })

    metrics = list(histories["fixed"][0])

    def series(policy, key):
        return [row[key] for row in histories[policy]]

    probe_report = {str(step): summarize_checkpoint(rows) for step, rows in checkpoints.items()}
    for step, result in probe_report.items():
        rows, initial = checkpoints[int(step)], checkpoints[0]
        result["paired_vs_zero"] = {
            "duration_mae": paired([r[0]["absolute_error"] / r[0]["count"] for r in rows],
                                   [r[0]["absolute_error"] / r[0]["count"] for r in initial]),
            "letter_brier": paired([r[1]["letter"] / r[2]["letter"] for r in rows],
                                   [r[1]["letter"] / r[2]["letter"] for r in initial]),
            "personal_final_cer": paired([r[3]["personal"]["final_errors"] / r[3]["personal"]["characters"] for r in rows],
                                         [r[3]["personal"]["final_errors"] / r[3]["personal"]["characters"] for r in initial]),
        }
    return {
        "profiles": len(donors), "practice_menu": len(menu), "probes_per_profile": len(panel),
        "evaluation_practice_after_calibration": 13, "profiles_with_weak_features": weak_profiles,
        "strategy": {policy: {key: mean(series(policy, key)) for key in metrics} for policy in POLICIES},
        "adaptive_minus_comparator": {
            policy: {key: paired(series("adaptive", key), series(policy, key)) for key in metrics}
            for policy in POLICIES if policy != "adaptive"
        },
        "matched_probes": probe_report,
    }


def summarize_checkpoint(rows):
    delay, brier, opportunities = Counter(), Counter(), Counter()
    correction = defaultdict(Counter)
    for d, b, n, c in rows:
        delay.update(d)
        brier.update(b)
        opportunities.update(n)
        for kind, counts in c.items():
            correction[kind].update(counts)
    return {
        "duration": delay,
        "mae_seconds": delay["absolute_error"] / delay["count"],
        "bias_seconds": delay["bias"] / delay["count"],
        "brier": {kind: brier[kind] / n for kind, n in opportunities.items()},
        "opportunities": opportunities,
        "correction": {kind: describe_correction(counts) for kind, counts in correction.items()},
    }


def capitalization(scenario):
    seed, donors = scenario_bank(scenario)
    names = CAP_WORDS[scenario].split()
    lower = " ".join(reversed(names))
    upper = lower.title()
    training = [" ".join(names[i:] + names[:i]).title() for i in range(len(names))]
    assert lower == upper.casefold() and len(lower) == len(upper)
    assert upper not in training
    result = defaultdict(lambda: defaultdict(Counter))
    for index, blocks in enumerate(donors):
        for condition in ("none", "isolated", "recurring"):
            history = []
            for step in range(1, 17):
                prompt = training[(step - 1) % len(training)]
                rate = .25 if condition == "recurring" else 0
                row = simulate(prompt, blocks, "modifier difficulty", rate, Random(f"{seed}:cap:{index}:{step}"), 0)
                if condition == "isolated" and step == 1:
                    # One controlled missed Shift. Shift itself is ignored by pace and repeat summaries.
                    row["words"][0]["final"] = row["words"][0]["final"].lower()
                summary = summarize_trial(row)
                history.insert(0, {"phrase_id": 2 + step, "practice": summary})
                if step in CHECKPOINTS:
                    choices = [recommend(history, "adaptive", prompts=pair) for pair in
                               ((lower, upper), (upper, lower))]
                    counts = result[condition][step]
                    counts.update(profiles=1, opportunities=sum(h["practice"]["exposure"]["shift"] for h in history),
                                  misses=sum(h["practice"]["errors"]["shift"] for h in history),
                                  prefers_upper=all(choice["text"] == upper for choice in choices),
                                  order_dependent=choices[0]["text"] != choices[1]["text"],
                                  explains_capital=all("capital letters" in choice["reason"] for choice in choices))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=tuple(VOCABULARY))
    args = parser.parse_args()
    development = {prompt.casefold() for panel in prompt_panels("development") for prompt in panel}
    evaluation = {prompt.casefold() for panel in prompt_panels("evaluation") for prompt in panel}
    assert development.isdisjoint(evaluation)
    RESULTS.mkdir(parents=True, exist_ok=True)
    strategy_path = RESULTS / f"{args.scenario}.json"
    caps_path = RESULTS / f"{args.scenario}-capitalization.json"
    strategy_path.write_text(json.dumps(evaluate(args.scenario), indent=2, sort_keys=True) + "\n")
    caps_path.write_text(json.dumps(capitalization(args.scenario), indent=2, sort_keys=True) + "\n")
    print(strategy_path, caps_path, sep="\n")


if __name__ == "__main__":
    main()
