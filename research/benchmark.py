"""Train difficulty baselines and evaluate correction and practice on held-out data."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from difflib import SequenceMatcher
import json
from random import Random
import re
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from difficulty import features, model_results, real_observations
from import_data import ROOT
from simulation_dataset import SPLITS, generate_trials, simulation_inputs
from simulator import profiles, simulate
from phrases import PHRASES
from typing_model import align, choose_phrase, correction, language_counts, metrics, summarize


def load_rows(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def update_edits(counter, target, observed):
    _, steps = align(target, observed)
    counter.update((a, b) for a, b in steps if a != b)


def corrected(text, learned=None, margin=.18, context=True, language=None, population=None):
    tokens = list(re.finditer(r"\b[A-Za-z]{2,24}\b", text))
    changes = []
    previous = ""
    for token in tokens:
        word = token.group()
        proposal = correction(word, previous, learned, context=context, language=language, population=population)
        if proposal and proposal["margin"] >= margin:
            changes.append((token.start(), token.end(), proposal["replacement"]))
        previous = word
    for start, end, replacement in reversed(changes):
        text = text[:start] + replacement + text[end:]
    return text


def grouped_confidence(pairs, seed=42):
    if not pairs:
        return {}
    values = [mean(deltas) for deltas in pairs.values() if deltas]
    if not values:
        return {}
    random = Random(seed)
    estimates = sorted(mean(random.choices(values, k=len(values))) for _ in range(500))
    return {"mean_paired_cer_delta": mean(values), "bootstrap_95": [estimates[12], estimates[487]],
            "groups": len(values)}


def false_correction_counts(target, original, corrected_text):
    intended, before, after = target.split(), original.split(), corrected_text.split()
    if len(before) != len(after):
        raise ValueError("Word corrections must preserve token count")
    matches = SequenceMatcher(None, intended, before, autojunk=False).get_matching_blocks()
    aligned = [index for match in matches for index in range(match.b, match.b + match.size)]
    return sum(before[index] != after[index] for index in aligned), len(aligned)


def correction_suite(groups, margin, language, population=None):
    combined = defaultdict(list)
    deltas = defaultdict(lambda: defaultdict(list))
    personalization_delta = defaultdict(list)
    for identity, rows in groups.items():
        learned = Counter()
        for index, (target, raw, elapsed, suppressed, manual) in enumerate(rows):
            if index >= 2:
                def apply(text, edits=None, context=True):
                    return corrected(text, edits, margin, context, language, population)
                variants = {"off": raw, "generic": apply(raw),
                            "personalized": apply(raw, learned),
                            "no_context": apply(raw, learned, context=False),
                            "repeat_filter": apply(suppressed, learned)}
                scored = {name: metrics(target, output, elapsed, manual) for name, output in variants.items()}
                personalization_delta[identity].append(scored["personalized"]["cer"] - scored["generic"]["cer"])
                for name, result in scored.items():
                    false_changes, eligible_words = false_correction_counts(target, raw, variants[name])
                    result.update(false_word_changes=false_changes, eligible_words=eligible_words)
                    combined[name].append(result | {"calibration": min(index, 5)})
                    deltas[name][identity].append(result["cer"] - scored["off"]["cer"])
            update_edits(learned, target, raw)

    def aggregate(rows):
        averaged = {key: round(mean(row[key] for row in rows), 5)
                    for key in ("cer", "effective_wpm", "manual_corrections", "false_word_changes")}
        eligible = sum(row["eligible_words"] for row in rows)
        false_changes = sum(row["false_word_changes"] for row in rows)
        return averaged | {"eligible_words": eligible, "false_word_changes_total": false_changes,
                           "false_word_change_rate": false_changes / eligible if eligible else None}

    results = {name: aggregate(rows) | grouped_confidence(deltas[name]) | {
        "trials": len(rows),
        "by_calibration_exposure": {str(n): aggregate([r for r in rows if r["calibration"] == n])
                                    for n in sorted({r["calibration"] for r in rows})},
    } for name, rows in combined.items()}
    if "personalized" in results:
        results["personalized"]["compared_to_generic"] = grouped_confidence(personalization_delta)
    return results


def for_correction(trials):
    groups = defaultdict(list)
    for identity, row in trials:
        filtered = "".join(event["key"] for event in row["events"]
                           if event["kind"] == "down" and not event["repeat"])
        groups[identity].append((row["target"], row["typed"], row["elapsed_ms"], filtered, 0))
    return groups


def practice_suite(test_profiles):
    result, fixed = {}, {}
    for strategy in ("fixed", "weak", "adaptive"):
        outcomes = {}
        for profile in test_profiles:
            history = []
            trial_results = []
            for index in range(8):
                phrase_id, target, _ = choose_phrase(history, strategy)
                row = simulate(target, profile, 1129 + index, alternative=True)
                stats = summarize(target, row["typed"], row["events"])
                history.insert(0, {"phrase_id": phrase_id, "stats": stats})
                if index >= 3:
                    trial_results.append(metrics(target, row["typed"], row["elapsed_ms"], 0)["cer"])
            outcomes[profile.id] = mean(trial_results)
        if strategy == "fixed":
            fixed = outcomes
        result[strategy] = {"selected_prompt_cer": mean(outcomes.values()), "profiles": len(outcomes),
                            "compared_to_fixed": grouped_confidence({
                                identity: [outcome - fixed[identity]] for identity, outcome in outcomes.items()
                            })}
    return result


def timing_sensitivity(timing, test_profiles, prompts, baseline_hold=90, baseline_latency=185):
    result = {}
    for source, report in timing.items():
        hold = report.get("distributions", {}).get("hold_ms", {}).get("median")
        latency = report.get("distributions", {}).get("latency_ms", {}).get("median")
        if not hold or not latency:
            continue
        scores = []
        for standard in test_profiles:
            profile = replace(standard, hold=standard.hold * hold / baseline_hold,
                              latency=standard.latency * latency / baseline_latency)
            for index in range(8):
                target = prompts[(index + profile.id) % len(prompts)]
                trial = simulate(target, profile, 10000 * profile.id + index, alternative=True)
                scores.append(metrics(target, trial["typed"], trial["elapsed_ms"], 0))
        result[source] = {"hold_ms": hold, "latency_ms": latency, "trials": len(scores),
                          "effective_wpm": mean(row["effective_wpm"] for row in scores),
                          "cer": mean(row["cer"] for row in scores)}
    return result


def save_plot(results, path):
    correction_results = results.get("synthetic_correction", {})
    if not correction_results:
        return
    names = list(correction_results)
    figure, axes = plt.subplots(figsize=(7.5, 3.7), layout="constrained")
    axes.bar([name.replace("_", " ") for name in names],
             [100 * correction_results[name]["cer"] for name in names], color="#245a46")
    axes.set_ylabel("Character error rate (%)")
    axes.set_title("Held-out synthetic correction benchmark")
    figure.savefig(path, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    output_dir = ROOT / "processed"
    output_dir.mkdir(parents=True, exist_ok=True)
    counts = (16, 8, 8) if args.quick else (64, 16, 24)
    selection, groups, timing, hold, latency = simulation_inputs(counts)
    generated = {split: list(generate_trials(split, selection[split], groups[split], 8)) for split in SPLITS}
    test_profiles = groups["test"]
    synthetic_data = {
        split: features((identity, row["observations"]) for identity, row in generated[split])
        for split in SPLITS
    }
    priors = {}
    population = Counter()
    training_prompts = set(selection["train"])
    for _, row in generated["train"]:
        update_edits(population, row["target"], row["typed"])
    result = {"seed": 42, "mode": "quick" if args.quick else "full",
              "synthetic_difficulty": model_results(synthetic_data, priors),
              "adaptive_replay": practice_suite(test_profiles),
              "timing_sensitivity": timing_sensitivity(timing, test_profiles, selection["test"], hold, latency)}

    real_path = output_dir / "aalto.jsonl"
    if real_path.exists():
        by_split = defaultdict(list)
        for row in load_rows(real_path):
            if row["replay_verified"]:
                by_split[row["split"]].append(row)
        for kind in ("participant", "target"):
            values = [{row[kind] for row in by_split[split]} for split in ("train", "validation", "test")]
            assert not any(a & b for i, a in enumerate(values) for b in values[i+1:])
        real_data = {split: features((row["participant"], list(real_observations(row)))
                                       for row in sorted(rows, key=lambda r: (r["participant"], r.get("started_ms") or r["trial"])))
                     for split, rows in by_split.items()}
        if set(real_data) == {"train", "validation", "test"}:
            result["aalto_difficulty"] = model_results(real_data, priors)
        real_groups = defaultdict(list)
        for row in sorted(by_split["test"], key=lambda r: (r["participant"], r.get("started_ms") or r["trial"])):
            if row["elapsed_ms"]:
                real_groups[row["participant"]].append((row["target"], row["typed"], row["elapsed_ms"], row["typed"], row.get("manual_corrections", 0)))
        for row in by_split["train"]:
            update_edits(population, row["target"], row["typed"])
        training_prompts.update(row["target"] for row in by_split["train"])
        real_language = language_counts(sorted(training_prompts))
        if args.quick:
            real_groups = dict(list(real_groups.items())[:12])
        result["aalto_correction"] = correction_suite(real_groups, .45, real_language, population)
        result["aalto_verified_trials"] = {split: len(rows) for split, rows in by_split.items()}

    language = language_counts(sorted(training_prompts))
    validation = for_correction(generated["validation"])
    threshold_scores = {threshold: correction_suite(validation, threshold, language, population)["personalized"]["cer"]
                        for threshold in (.18, .45, .9, 1.1)}
    threshold = min(threshold_scores, key=lambda value: (threshold_scores[value], -value))
    result["correction_threshold"] = {"selected": threshold, "validation_cer": threshold_scores}
    result["synthetic_correction"] = correction_suite(for_correction(generated["test"]), threshold, language, population)
    result["synthetic_split"] = {split: {"profiles": sorted({identity for identity, _ in rows}),
                                          "trials": len(rows)}
                                 for split, rows in generated.items()}
    suffix = "-quick" if args.quick else ""
    report = output_dir / f"benchmark{suffix}.json"
    report.write_text(json.dumps(result, indent=2) + "\n")
    if not args.quick:
        temporary = output_dir / "runtime-priors.tmp"
        temporary.write_text(json.dumps({
            "difficulty": priors, "margin": threshold,
            "edits": [[a, b, n] for (a, b), n in sorted(population.items())],
            "language": [dict(language[0]), [[a, b, n] for (a, b), n in sorted(language[1].items())]],
        }) + "\n")
        temporary.replace(output_dir / "runtime-priors.json")
    save_plot(result, output_dir / f"correction-benchmark{suffix}.png")
    print(json.dumps({"synthetic_correction": {key: value["cer"] for key, value in result["synthetic_correction"].items()},
                      "aalto_verified_trials": result.get("aalto_verified_trials"),
                      "report": str(report)}, indent=2))


if __name__ == "__main__":
    main()
