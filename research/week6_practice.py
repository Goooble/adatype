"""Fit aggregate practice priors and replay the live selector on frozen motor-first trials."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import mean, median

from motor_correction import profile_rows
from motor_evaluate import read_verified
from motor_timing import OUTPUT
from practice import DURATION_BUDGET_MS, feature_kind, is_letter, practice_stats, recommend
from typing_model import align

RESULTS = OUTPUT.parent / "week6"
PRIORS = Path(__file__).resolve().parents[1] / "backend" / "practice-priors.json"
STRATEGIES = ("fixed", "weak", "adaptive")
CALIBRATION = 3
ROUNDS = 8


def summarize_trial(row, repeat_filtered=False):
    words = [w["target"] if w["repair_actions"] else w["filtered"] for w in row["words"]] if repeat_filtered else [
        w["final"] for w in row["words"]
    ]
    events = [{"ms": ms, "kind": action, "key": key, "repeat": repeat}
              for ms, action, key, repeat, _ in row["events"]]
    corrections = sum(event["key"] == "Backspace" and event["kind"] == "down" for event in events)
    return practice_stats(row["target"], " ".join(words), events, corrections)


def fit_priors(manifest):
    exposures, misses = Counter(), Counter()
    paces, variability = [], []
    repairs = repeats = presses = 0
    for group in profile_rows(read_verified("train", manifest)):
        stats = [summarize_trial(row) for row in group]
        paces.append(median(s["pace"] for s in stats if s["pace"] is not None))
        variability.append(median(s["variation"] for s in stats if s["variation"] is not None))
        for summary in stats:
            for key, count in summary["exposure"].items():
                exposures[feature_kind(key)] += count
            for key, count in summary["errors"].items():
                misses[feature_kind(key)] += count
            repairs += summary["corrections"]
            repeats += summary["held_repeats"]
            presses += summary["letter_presses"]
    return {
        "error_rates": {kind: round((misses[kind] + 1) / (n + 2), 6)
                        for kind, n in sorted(exposures.items())},
        "pace": round(median(paces), 2),
        "variation": round(median(variability), 6),
        "repair_rate": round(repairs / exposures["letter"], 6),
        "repeat_rate": round(repeats / presses, 6),
    }


def evaluate(split, manifest, priors):
    outcomes = defaultdict(lambda: defaultdict(list))
    diagnostics = Counter()
    for group in profile_rows(read_verified(split, manifest)):
        prompts = [row["target"] for row in group]
        history = []
        attempted_errors = set()
        for row in group[:CALIBRATION]:
            stats = summarize_trial(row)
            history.insert(0, {"phrase_id": row["trial"], "practice": stats})
            attempted_errors.update(key for key, n in stats["errors"].items() if len(key) == 1 and n)
        family = group[0]["family"]
        diagnostics["profiles_with_calibration_case_miss"] += any(
            h["practice"]["errors"]["shift"] for h in history
        )
        diagnostics["profiles_with_calibration_letter_miss"] += bool(attempted_errors)

        for strategy in STRATEGIES:
            seen = history.copy()
            eligible = prompts.copy()
            # Every frozen profile has one outcome per prompt. Calibration and selected rows
            # leave the choice set, and the selector sees no observations for the other prompts.
            for row in seen:
                eligible[row["phrase_id"]] = ""
            within = []
            for _ in range(ROUNDS):
                choice = recommend(seen, strategy, prompts=eligible, priors=priors)
                index = choice["id"]
                row = group[index]
                eligible[index] = ""
                stats = summarize_trial(row)
                seen.insert(0, {"phrase_id": index, "practice": stats})
                target = row["target"]
                keys = [key.lower() for key in target if is_letter(key)]
                before = " ".join(word["initial"] for word in row["words"])
                seconds = (row["elapsed_ms"] - row["physical"][0][0]) / 1000
                estimate = choice["estimated_seconds"]
                within.append({
                    "characters": len(target),
                    "observed_seconds": seconds,
                    "over_ten_seconds": seconds > DURATION_BUDGET_MS / 1000,
                    "estimate_absolute_error_seconds": abs(seconds - estimate),
                    "initial_cer": align(target, before)[0] / len(target),
                    "calibration_error_key_share": sum(key in attempted_errors for key in keys) / len(keys),
                    "capital_count": sum(key.isupper() for key in target),
                    "backspaces": stats["corrections"],
                })
            aggregated = {name: mean(row[name] for row in within) for name in within[0]}
            outcomes["all"][strategy].append(aggregated)
            outcomes[family][strategy].append(aggregated)

        # Use zero-repair trials to isolate repeat filtering from the simulated repair script.
        for row in group[CALIBRATION:]:
            if row["repair_ms"] or not any(w["initial"] != w["filtered"] for w in row["words"]):
                continue
            visible, filtered = summarize_trial(row), summarize_trial(row, repeat_filtered=True)
            assert visible["repeat_keys"] == filtered["repeat_keys"] and filtered["held_repeats"]
            diagnostics["repeat_trials_where_text_differs_but_signal_persists"] += 1
            diagnostics["repeat_trials_with_no_remaining_letter_error"] += not any(
                count for key, count in filtered["errors"].items() if len(key) == 1
            )

    return {
        "split": split, "calibration_trials": CALIBRATION, "selected_trials_per_profile": ROUNDS,
        "diagnostics": diagnostics,
        "by_family": {family: {strategy: {"profiles": len(rows), **{
            name: round(mean(row[name] for row in rows), 6) for name in rows[0]
        }} for strategy, rows in strategies.items()} for family, strategies in outcomes.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("fit", "validation", "test"))
    args = parser.parse_args()
    manifest = json.loads((OUTPUT / "simulation-manifest.json").read_text())
    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.stage == "fit":
        result = fit_priors(manifest)
        path = RESULTS / "priors.json"
    else:
        priors = json.loads(PRIORS.read_text())
        result = evaluate(args.stage, manifest, priors)
        path = RESULTS / f"{args.stage}.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(path)


if __name__ == "__main__":
    main()
