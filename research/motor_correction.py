"""Fit a small edit-channel model and evaluate the motor-first correction tradeoffs."""
from collections import Counter
from functools import lru_cache
import json
from math import exp, log
import re
from statistics import mean

from benchmark import false_correction_counts
from import_data import ROOT
from motor_evaluate import read_verified
from motor_simulator import CALIBRATION
from motor_timing import OUTPUT
from typing_model import align, correction, edit_cost, frequency, language_counts, research_artifacts, variants


def update(target, observed, exposures, edits):
    _, steps = align(target.lower(), observed.lower())
    exposures.update(target.lower())
    exposures[""] += len(target) + 1
    edits.update((a, b) for a, b in steps if a != b)


@lru_cache(maxsize=32768)
def candidates(word):
    return sorted({word, *(key for key in variants(word) if frequency(key) >= 2.5)})


def ranker(exposures, edits, language, personal=None):
    _, context = language

    @lru_cache(maxsize=16384)
    def cost(target, observed):
        if target == observed:
            return 0
        # Geometry supplies a small prior. Training estimates each observed edit channel.
        previous = .03 * exp(-2 * edit_cost(target, observed))
        opportunities = exposures[target] if len(target) < 2 else min(exposures[c] for c in target)
        prob = (edits[target, observed] + 100 * previous) / (opportunities + 100)
        if personal is not None:
            personal_exposure, personal_edits = personal
            n = personal_exposure[target] if len(target) < 2 else min(personal_exposure[c] for c in target)
            prob = (personal_edits[target, observed] + 40 * prob) / (n + 40)
        return -.5 * log(min(prob, 1))

    @lru_cache(maxsize=16384)
    def propose(word, previous):
        lower = word.lower()
        if not re.fullmatch("[a-z]{2,24}", lower) or frequency(lower) >= 4:
            return word, 0
        ranked = sorted((.9 * frequency(option) - align(option, lower, cost)[0]
                         + .25 * log(1 + context[previous.lower(), option]), option)
                        for option in candidates(lower))
        best, option = ranked[-1]
        if option == lower or len(ranked) < 2:
            return word, 0
        if word.isupper():
            option = option.upper()
        elif word.istitle():
            option = option.capitalize()
        return option, best - ranked[-2][0]

    return propose


@lru_cache(maxsize=16384)
def legacy(word, previous):
    artifacts = research_artifacts()
    proposal = correction(word, previous, language=artifacts.get("language"), population=artifacts.get("edits"))
    return proposal["replacement"] if proposal and proposal["automatic"] and proposal["margin"] >= artifacts.get("margin", .18) else word


def score_trial(row, changed):
    intended, initial, final = [], [], []
    counts = Counter()
    repair_ms = 0
    for item, assisted in zip(row["words"], changed, strict=True):
        original, target = item["initial"], item["target"]
        correct = assisted == target
        counts["words"] += 1
        counts["initial_wrong_words"] += original != target
        counts["changes"] += assisted != original
        counts["correct_changes"] += assisted != original and correct
        counts["false_changes"] += original == target and not correct
        counts["wrong_replacements"] += original != target and assisted != original and not correct
        if item["repair_actions"] and not correct:
            # Replay the planned repair on the assisted suffix. No additional detection is assumed.
            common = 0
            while common < min(len(target), len(assisted)) and target[common] == assisted[common]:
                common += 1
            actions = len(assisted) + len(target) - 2 * common
            counts["manual_actions"] += actions
            repair_ms += item["repair_ms"] * actions / item["repair_actions"]
            submitted = target
        else:
            submitted = assisted
        intended.append(target)
        initial.append(assisted)
        final.append(submitted)
    prompt, observed, submitted = map(" ".join, (intended, initial, final))
    errors = align(prompt, submitted)[0]
    counts["characters"] = len(prompt)
    counts["assisted_before_repair_errors"] = align(prompt, observed)[0]
    counts["final_errors"] = errors
    time_ms = max(1, row["elapsed_ms"] - row["repair_ms"] + repair_ms)
    return counts, 12000 * max(0, len(prompt) - errors) / time_ms


def profile_rows(rows):
    group = []
    for row in rows:
        if group and group[-1]["profile"] != row["profile"]:
            yield group
            group = []
        group.append(row)
    if group:
        yield group


def evaluate(split, manifest, pooled, population_ranker, language, thresholds):
    totals, speeds = {}, {}
    for group in profile_rows(read_verified(split, manifest)):
        personal = Counter(), Counter()
        for row in group[:CALIBRATION]:
            for item in row["words"]:
                update(item["target"], item["initial"], *personal)
        individual = ranker(*pooled, language, personal)
        for row in group[CALIBRATION:]:
            originals = [word["initial"] for word in row["words"]]
            previous = ["", *originals[:-1]]
            variations = {"off": originals,
                          "repeat_filter": [word["filtered"] for word in row["words"]],
                          "legacy_automatic": [legacy(*p) for p in zip(originals, previous)]}
            for name, propose in (("pooled", population_ranker), ("personalized", individual)):
                proposals = [propose(*pair) for pair in zip(originals, previous)]
                for threshold in thresholds[name]:
                    variations[f"{name}@{threshold}"] = [
                        replacement if margin >= threshold else word
                        for word, (replacement, margin) in zip(originals, proposals)
                    ]
            trial_scores = {}
            for name, changed in variations.items():
                words = tuple(changed)
                if words not in trial_scores:
                    trial_scores[words] = score_trial(row, words)
                counts, speed = trial_scores[words]
                for cohort in ("all", row["family"]):
                    key = (cohort, name)
                    totals.setdefault(key, Counter()).update(counts)
                    speeds.setdefault(key, []).append(speed)
    metrics = {}
    for (cohort, name), counts in totals.items():
        values = counts | {
            "final_cer": counts["final_errors"] / counts["characters"],
            "pre_repair_cer": counts["assisted_before_repair_errors"] / counts["characters"],
            "false_changes_per_100_words": 100 * counts["false_changes"] / counts["words"],
            "change_precision": counts["correct_changes"] / counts["changes"] if counts["changes"] else None,
            "correction_recall": counts["correct_changes"] / counts["initial_wrong_words"]
            if counts["initial_wrong_words"] else None,
            "simulated_effective_wpm": mean(speeds[cohort, name]),
            "manual_actions_per_trial": counts["manual_actions"] / len(speeds[cohort, name]),
            "trials": len(speeds[cohort, name]),
        }
        metrics.setdefault(cohort, {})[name] = dict(values)
    return metrics


def aalto_secondary(pooled_propose, margin):
    path = ROOT / "processed" / "aalto.jsonl"
    if not path.exists():
        return {"status": "local audit import unavailable"}
    with path.open() as stream:
        rows = [r for line in stream if (r := json.loads(line))["split"] == "test" and r["replay_verified"]]
    rows.sort(key=lambda r: (r["participant"], r["started_ms"] or r["trial"]))
    counts = Counter()
    result = {key: Counter() for key in ("off", "legacy_automatic", "motor_pooled")}
    for row in rows:
        counts[row["participant"]] += 1
        if counts[row["participant"]] <= 2:
            continue
        words = list(re.finditer(r"[A-Za-z]+", row["typed"]))
        outputs = {key: row["typed"] for key in result}
        for index in reversed(range(len(words))):
            word = words[index]
            previous = words[index - 1].group() if index else ""
            candidate, confidence = pooled_propose(word.group(), previous)
            for key, replacement in (
                ("legacy_automatic", legacy(word.group(), previous)),
                ("motor_pooled", candidate if confidence >= margin else word.group()),
            ):
                outputs[key] = outputs[key][:word.start()] + replacement + outputs[key][word.end():]
        for name, output in outputs.items():
            false, eligible = false_correction_counts(row["target"], row["typed"], output)
            result[name].update(errors=align(row["target"], output)[0], chars=len(row["target"]),
                                false_word_changes=false, already_correct_words=eligible, trials=1)
    return {name: dict(values) | {"cer": values["errors"] / values["chars"]}
            for name, values in result.items()}


def main():
    manifest = json.loads((OUTPUT / "simulation-manifest.json").read_text())
    model = Counter(), Counter()
    prompts = set()
    for row in read_verified("train", manifest):
        prompts.add(row["target"])
        for item in row["words"]:
            update(item["target"], item["initial"], *model)
    language = language_counts(sorted(prompts))
    shared_ranker = ranker(*model, language)
    grid = (.4, .7, 1.0, 1.3, 1.6, 2.0)
    validation = evaluate("validation", manifest, model, shared_ranker, language, {"pooled": grid, "personalized": grid})
    allowed_false = .2
    selected = {}
    for kind in ("pooled", "personalized"):
        options = [threshold for threshold in grid
                   if validation["all"][f"{kind}@{threshold}"]["false_changes_per_100_words"] <= allowed_false]
        selected[kind] = min(options, key=lambda threshold: (
            validation["all"][f"{kind}@{threshold}"]["pre_repair_cer"], -threshold)) if options else float("inf")
    test = evaluate("test", manifest, model, shared_ranker, language, {key: [value] for key, value in selected.items()})
    result = {"validation_false_changes_cap_per_100_words": allowed_false,
              "selected_thresholds": {key: value if value != float("inf") else "abstain" for key, value in selected.items()},
              "validation": validation["all"], "test": test,
              "aalto_secondary": aalto_secondary(shared_ranker, selected["pooled"])}
    (OUTPUT / "correction-evaluation.json").write_text(json.dumps(result, indent=2) + "\n")
    (OUTPUT / "correction-model.json").write_text(json.dumps({
        "exposures": dict(model[0]), "edits": [[a, b, n] for (a, b), n in sorted(model[1].items())],
        "train_prompt_language": sorted(prompts), "thresholds": result["selected_thresholds"],
    }, indent=2) + "\n")
    print(OUTPUT / "correction-evaluation.json")


if __name__ == "__main__":
    main()
