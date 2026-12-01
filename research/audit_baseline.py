"""Reproduce the frozen Week 4 evaluation and export scored examples locally."""
from collections import Counter
import csv
import json
from math import expm1
from random import Random
from statistics import mean

from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, median_absolute_error

from difficulty import features, real_observations, training_matrix
from import_data import ROOT
from simulation_dataset import SPLITS
from train_difficulty import CALIBRATION, check_disjoint, read_jsonl, verify_synthetic


def pooled_priors(points, labels):
    counts, positives = Counter(), Counter()
    for row, label in zip(points, labels):
        counts[tuple(row[:2])] += 1
        positives[tuple(row[:2])] += label
    prevalence = sum(labels) / len(labels)
    return prevalence, {key: (positives[key] + 20 * prevalence) / (n + 20)
                        for key, n in counts.items()}


def statistical_predictions(points, prevalence, rates):
    pooled = [rates.get(tuple(row[:2]), prevalence) for row in points]
    personal = []
    for row, prior in zip(points, pooled):
        n = round(expm1(row[6]))
        misses = max(0, round(row[7] * (n + 5) - .5))
        personal.append((misses + 20 * prior) / (n + 20))
    return {"chance": [prevalence] * len(points), "population_key": pooled, "personalized_key": personal}


def score(task, labels, predictions):
    if task == "error":
        return {"average_precision": float(average_precision_score(labels, predictions)),
                "brier": float(brier_score_loss(labels, predictions))}
    return {"median_absolute_error_ms": float(median_absolute_error(labels, predictions))}


def reproduce(trials, source, writer):
    examples = {split: features(rows, calibration_trials=None if split == "train" else CALIBRATION,
                                extended=True) for split, rows in trials.items()}
    result = {}
    for task, column, estimators in (
        ("error", 1, {"linear": LogisticRegression(max_iter=500),
                      "boosted": HistGradientBoostingClassifier(max_iter=60, random_state=42)}),
        ("latency", 2, {"linear": Ridge(),
                        "boosted": HistGradientBoostingRegressor(max_iter=60, random_state=42)}),
    ):
        train_x, train_y = training_matrix(examples["train"], column)
        for model in estimators.values():
            model.fit(train_x, train_y)
        result[task] = {}
        for split in SPLITS:
            points, labels = training_matrix(examples[split], column)
            predictions = {"pooled": [row[9] if column == 1 else 1000 * row[10] for row in points]}
            if split != "train":
                predictions.update({
                    name: model.predict_proba(points)[:, 1] if column == 1 else model.predict(points)
                    for name, model in estimators.items()
                })
                if column == 1:
                    predictions.update(statistical_predictions(points, *pooled_priors(train_x, train_y)))
                for name, estimates in predictions.items():
                    writer.writerows((source, task, split, name, index, actual, estimate)
                                     for index, (actual, estimate) in enumerate(zip(labels, estimates)))
            counts = {"observations": len(labels)}
            if column == 1:
                counts.update(positives=sum(labels), prevalence=sum(labels) / len(labels))
            result[task][split] = counts | {"scores": {name: score(task, labels, estimates)
                                                       for name, estimates in predictions.items()}}
    return result


def main():
    processed = ROOT / "processed"
    aalto = read_jsonl(processed / "aalto.jsonl")
    pool = {split: [row for row in aalto if row["split"] == split] for split in SPLITS}
    check_disjoint(pool, "participant")
    diagnostic = {}
    for split, rows in pool.items():
        diagnostic[split] = {}
        for name, accepted in (("replay_verified", True), ("replay_unverified", False)):
            cohort = [row for row in rows if row["replay_verified"] == accepted]
            labels = [item["error"] for row in cohort for item in real_observations(row)
                      if "a" <= item["key"] <= "z"]
            diagnostic[split][name] = {"trials": len(cohort), "letters": len(labels), "errors": sum(labels),
                                       "prevalence": sum(labels) / len(labels),
                                       "trials_with_backspace": sum(bool(row["manual_corrections"]) for row in cohort)}
    synthetic_path = processed / "synthetic"
    manifest = json.loads((synthetic_path / "manifest.json").read_text())
    synthetic = {split: verify_synthetic(synthetic_path, manifest, split) for split in SPLITS}
    check_disjoint(synthetic, "profile_id")
    trial_sets = {
        "synthetic": {split: [(row["profile_id"], row["observations"]) for row in rows]
                      for split, rows in synthetic.items()},
        "aalto": {split: [(row["participant"], list(real_observations(row)))
                          for row in sorted(rows, key=lambda r: (r["participant"], r.get("started_ms") or r["trial"]))
                          if row["replay_verified"]] for split, rows in pool.items()},
    }
    output = processed / "verification"
    output.mkdir(exist_ok=True)
    with (output / "original_predictions.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["source", "task", "split", "model", "example", "actual", "prediction"])
        results = {name: reproduce(trials, name, writer) for name, trials in trial_sets.items()}
    reference = json.loads((processed / "difficulty" / "evaluation.json").read_text())
    for source, outcomes in results.items():
        for task, splits in outcomes.items():
            for split in ("validation", "test"):
                for name in ("pooled", "linear", "boosted"):
                    original = reference[source]["models"][task][split][name]
                    recreated = splits[split]["scores"][name]
                    if any(abs(original[key] - recreated[key]) > 1e-10 for key in original):
                        raise ValueError(f"Original result changed for {source}/{task}/{split}/{name}")
    original_test = results["aalto"]["error"]["test"]
    n, positives = original_test["observations"], original_test["positives"]
    rng = Random(42)
    random_ap = sorted(mean(index / rank for index, rank in enumerate(
        sorted(rng.sample(range(1, n + 1), positives)), 1)) for _ in range(5000))
    result = {"replay_filter": diagnostic, "original": results,
              "random_ranking": {"runs": len(random_ap), "median": random_ap[len(random_ap) // 2],
                                 "p95": random_ap[int(.95 * len(random_ap))],
                                 "fraction_at_least_linear": mean(value >= original_test["scores"]["linear"]["average_precision"]
                                                                 for value in random_ap)}}
    (output / "baseline.json").write_text(json.dumps(result, indent=2) + "\n")
    print(output / "baseline.json")


if __name__ == "__main__":
    main()
