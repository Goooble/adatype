"""Train difficulty baselines and evaluate correction and practice on held-out data."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from difflib import SequenceMatcher
import json
from math import log1p
from random import Random
import re
from statistics import mean, median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, median_absolute_error

from import_data import ROOT, normalize
from simulator import profiles, simulate
from phrases import PHRASES
from typing_model import POSITIONS, align, choose_phrase, correction, language_counts, metrics, summarize


def load_rows(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def calibration(exposures, errors, timing, key, previous):
    pair = previous + key
    return [log1p(exposures[key]), (errors[key] + .5) / (exposures[key] + 5),
            log1p(exposures[pair]), (errors[pair] + .5) / (exposures[pair] + 5),
            median(timing.get(pair, [180])) / 1000]


def feature_vector(key, previous, exposures, errors, timing):
    y, x = POSITIONS.get(key, (-1, -1))
    py, px = POSITIONS.get(previous, (-1, -1))
    return [y, x, py, px, abs(x - px), abs(y - py), *calibration(exposures, errors, timing, key, previous)]


def features(trials):
    result = []
    history = defaultdict(lambda: (Counter(), Counter(), defaultdict(list)))
    for identity, observations in trials:
        counts, errors, timings = history[identity]
        for item in observations:
            key, previous = item["key"], item["previous"]
            if key in POSITIONS:
                result.append((feature_vector(key, previous, counts, errors, timings),
                               int(item["error"]), item["latency"]))
        # All features for this trial were calculated from completed earlier trials.
        for item in observations:
            key, pair = item["key"], item["previous"] + item["key"]
            counts.update([key])
            if len(pair) == 2:
                counts.update([pair])
                if item["latency"] is not None:
                    timings[pair].append(item["latency"])
            if item["error"]:
                errors.update([key])
                if len(pair) == 2:
                    errors.update([pair])
    return result


def real_observations(row):
    _, steps = align(row["target"], row["typed"])
    eligible = {index for index, (wanted, typed) in enumerate(steps) if wanted == typed and len(typed) == 1}
    observed = "".join(typed for _, typed in steps)
    keys = [(key, press) for key, press, _ in row["events"] if key in POSITIONS]
    key_positions = [index for index, key in enumerate(observed) if key in POSITIONS]
    times = {}
    if [key for key, _ in keys] == [observed[index] for index in key_positions]:
        for i in range(1, len(keys)):
            delta = keys[i][1] - keys[i - 1][1]
            if 15 <= delta <= 3000:
                times[key_positions[i]] = delta
    previous, position = "", 0
    for index, (wanted, typed) in enumerate(steps):
        if wanted:
            yield {"key": wanted[0], "previous": previous, "error": wanted != typed,
                   "latency": times.get(position) if index in eligible else None}
            previous = wanted[-1]
        position += len(typed)


def training_matrix(rows, output):
    selected = [row for row in rows if row[output] is not None]
    x = [row[0] for row in selected]
    y = [row[output] for row in selected]
    return x, y


def model_results(data, destination):
    summary = {}
    for description, output, models in [
        ("error", 1, {"linear": LogisticRegression(max_iter=500),
                      "boosted": HistGradientBoostingClassifier(max_iter=60, random_state=42)}),
        ("latency", 2, {"linear": Ridge(),
                        "boosted": HistGradientBoostingRegressor(max_iter=60, random_state=42)}),
    ]:
        train_x, train_y = training_matrix(data["train"], output)
        val_x, val_y = training_matrix(data["validation"], output)
        test_x, test_y = training_matrix(data["test"], output)
        if not (train_y and val_y and test_y) or (output == 1 and len(set(train_y)) < 2):
            continue

        def score(actual, estimate):
            if output == 1:
                return {"average_precision": float(average_precision_score(actual, estimate)),
                        "brier": float(brier_score_loss(actual, estimate))}
            return {"median_absolute_error_ms": float(median_absolute_error(actual, estimate))}

        def predict(name, points):
            if name == "pooled":
                return [row[-2] if output == 1 else 1000 * row[-1] for row in points]
            model = models[name]
            return model.predict_proba(points)[:, 1] if output == 1 else model.predict(points)

        for model in models.values():
            model.fit(train_x, train_y)
        names = ["pooled", *models]
        validation = {name: score(val_y, predict(name, val_x)) for name in names}
        metric = "brier" if output == 1 else "median_absolute_error_ms"
        winner = min(names, key=lambda name: round(validation[name][metric], 6))
        summary[description] = {"selected": winner, "validation": validation,
                                "test": {name: score(test_y, predict(name, test_x)) for name in names},
                                "test_observations": len(test_y)}
        if destination is not None:
            neutral = [feature_vector(key, previous, Counter(), Counter(), {})
                       for previous in POSITIONS for key in POSITIONS]
            destination[description] = {a + b: round(float(value), 5)
                                        for (a, b), value in zip(((a, b) for a in POSITIONS for b in POSITIONS),
                                                                 predict(winner, neutral))}
    return summary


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
    york = ROOT / "raw" / "phrases2.txt"
    york_phrases = [normalize(line) for line in york.read_text().splitlines() if line.strip()] if york.exists() else []
    selection = PHRASES[:12], PHRASES[12:17], tuple(york_phrases[:30]) or PHRASES[17:]
    assert not any(set(a) & set(b) for i, a in enumerate(selection) for b in selection[i+1:])
    timing_file = output_dir / "timing-audit.json"
    timing = json.loads(timing_file.read_text()) if timing_file.exists() else {}
    tappy = timing.get("tappy", {}).get("distributions", {})
    hold = tappy.get("hold_ms", {}).get("median", 90)
    latency = tappy.get("latency_ms", {}).get("median", 185)

    generated, synthetic_data, test_profiles = {}, {}, []
    for split_index, split in enumerate(("train", "validation", "test")):
        count = (16, 8, 8)[split_index] if args.quick else (64, 16, 24)[split_index]
        population = profiles(301 + split_index, count, offset=1000 * split_index,
                              hold=hold, latency=latency, stress=split == "test")
        if split == "test":
            test_profiles = population
        available = selection[split_index]
        generated[split] = [(profile.id, simulate(available[(index + profile.id) % len(available)], profile,
                                                   10000 * profile.id + index, alternative=split == "test"))
                            for profile in population for index in range(8)]
        rows = features((identity, row["observations"]) for identity, row in generated[split])
        synthetic_data[split] = rows
    priors = {}
    population = Counter()
    training_prompts = set(selection[0])
    for _, row in generated["train"]:
        update_edits(population, row["target"], row["typed"])
    result = {"seed": 42, "mode": "quick" if args.quick else "full",
              "synthetic_difficulty": model_results(synthetic_data, priors),
              "adaptive_replay": practice_suite(test_profiles),
              "timing_sensitivity": timing_sensitivity(timing, test_profiles, selection[2], hold, latency)}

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
