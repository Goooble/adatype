"""Evaluate corrected labels on the original cohort, selecting changes on validation."""
from collections import defaultdict
import csv
import json
from statistics import mean

import numpy as np
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from aalto_labels import final_observations
from audit_baseline import pooled_priors, score, statistical_predictions
from difficulty import features, real_observations
from import_data import ROOT
from train_difficulty import check_disjoint, read_jsonl
from typing_model import align

SETTINGS = {
    "original_features": (False, False),
    "replayed_timing": (True, False),
    "all_training_text": (True, True),
}


def labels_and_timing(row, events, restored):
    corrected = list(final_observations(row, events))
    if restored:
        return corrected
    # Hold the corrected prediction target fixed when comparing the old feature approach.
    legacy = iter(real_observations(row))
    position = 0
    for expected, _ in align(row["target"], row["typed"])[1]:
        if expected:
            prior = next(legacy)
            corrected[position]["latency"] = prior["latency"]
            corrected[position]["hold"] = prior["hold"]
            position += len(expected)
    return corrected


def fold(rows, track, observations, prefix):
    stream = [(row["participant"], observations(row)) for row in rows]
    examples = features(stream, calibration_trials=prefix, extended=True)
    stamps, seen = [], defaultdict(int)
    for row, (_, series) in zip(rows, stream):
        identity = row["participant"]
        if prefix is None or seen[identity] >= prefix:
            stamps.extend((identity, row["trial"], item["key"]) for item in series if "a" <= item["key"] <= "z")
        seen[identity] += 1
    if len(stamps) != len(examples):
        raise ValueError(f"{track}: feature/example identity mismatch")
    return np.asarray([r[0] for r in examples]), np.asarray([r[1] for r in examples]), stamps, examples


def aggregate(labels, predictions, stamps):
    result = {}
    for level, column in (("exercise", 1), ("key", 2)):
        groups = defaultdict(list)
        for (participant, trial, key), actual, predicted in zip(stamps, labels, predictions):
            groups[(participant, trial if column == 1 else key)].append((actual, predicted))
        minimum = 1 if level == "exercise" else 3
        pairs = [(mean(float(y) for y, _ in group), mean(float(p) for _, p in group))
                 for group in groups.values() if len(group) >= minimum]
        actual, forecast = zip(*pairs)
        rank = spearmanr(actual, forecast).statistic if len(set(forecast)) > 1 else None
        result[level] = {"groups": len(pairs), "positive_groups": sum(y > 0 for y in actual),
                         "minimum_opportunities": minimum,
                         "mae": mean(abs(y - p) for y, p in pairs),
                         "spearman": float(rank) if rank is not None and np.isfinite(rank) else None}
    return result


def predictors(x, y, boosted=True):
    priors = pooled_priors(x, y)
    linear = LogisticRegression(max_iter=500).fit(x, y)
    balanced = LogisticRegression(max_iter=500, class_weight="balanced").fit(x, y)
    tree = HistGradientBoostingClassifier(max_iter=60, random_state=42).fit(x, y) if boosted else None

    def predict(points):
        values = statistical_predictions(points, *priors)
        values.update(original_pooled=points[:, 9], linear=linear.predict_proba(points)[:, 1],
                      balanced_linear=balanced.predict_proba(points)[:, 1])
        if tree is not None:
            values["boosted"] = tree.predict_proba(points)[:, 1]
        return values

    return predict


def main():
    processed = ROOT / "processed"
    output = processed / "verification"
    all_rows = sorted(read_jsonl(processed / "aalto.jsonl"),
                      key=lambda row: (row["participant"], row.get("started_ms") or row["trial"]))
    audits = {(row["participant"], row["trial"]): row for row in read_jsonl(output / "aalto_event_audit.jsonl")}
    verified = {split: [row for row in all_rows if row["split"] == split and row["replay_verified"]]
                for split in ("train", "validation", "test")}
    train_all = [row for row in all_rows if row["split"] == "train"]
    check_disjoint(verified | {"train": train_all}, "participant")
    result = {"target": "final-text letter-position errors including insertions and both swap positions",
              "validation": {}, "test": {}, "calibration": {}}
    prepared, fitted = {}, {}
    for setting, (restored, expanded) in SETTINGS.items():
        def observations(row):
            events = audits[row["participant"], row["trial"]]
            return labels_and_timing(row, events, restored)

        train, validation = train_all if expanded else verified["train"], verified["validation"]
        x, y, _, x_rows = fold(train, setting, observations, None)
        points, labels, stamps, val_rows = fold(validation, setting, observations, 2)
        prediction = predictors(x, y)
        estimates = prediction(points)
        result["validation"][setting] = {
            "train_trials": len(train), "train_letters": len(y), "train_positives": int(y.sum()),
            "train_timing_labels": sum(latency is not None for _, _, latency in x_rows),
            "validation_timing_labels": sum(latency is not None for _, _, latency in val_rows),
            "positives": int(labels.sum()), "letters": len(labels),
            "scores": {name: score("error", labels, values) for name, values in estimates.items()},
            "aggregate": {name: aggregate(labels, values, stamps) for name, values in estimates.items()
                          if name in ("chance", "population_key", "personalized_key")},
        }
        prepared[setting] = {id(row): observations(row) for row in verified["test"]}
        if setting == "all_training_text":
            prepared["calibration"] = {id(row): observations(row) for row in validation}
        fitted[setting] = prediction

    # Predeclared rule: pick ranking by validation AP, then Brier, then the fixed iteration order.
    # Class-weighted LR allocates priority to errors but its raw probabilities are uncalibrated.
    candidates = [(setting, name, value)
                  for setting, trial in result["validation"].items() for name, value in trial["scores"].items()
                  if name != "original_pooled" and value["brier"] <= trial["scores"]["chance"]["brier"] * 1.05]
    selected, name, _ = max(candidates, key=lambda choice: (choice[2]["average_precision"], -choice[2]["brier"]))
    result["selection"] = {"setting": selected, "model": name}

    validation = verified["validation"]
    eligible = set()
    counts = defaultdict(int)
    for row in validation:
        counts[row["participant"]] += 1
        if counts[row["participant"]] > 2:
            eligible.add(row["participant"])
    observations = lambda row: prepared["calibration"][id(row)]
    for prefix in (0, 1, 2):
        history, scored, ticks = [], [], defaultdict(int)
        for row in validation:
            identity = row["participant"]
            if identity not in eligible:
                continue
            tick = ticks[identity]
            ticks[identity] += 1
            if tick < prefix:
                history.append(row)
            elif tick >= 2:
                scored.append(row)
        x, y, stamps, _ = fold(history + scored, "calibration", observations, prefix)
        values = fitted["all_training_text"](x)["personalized_key"]
        result["calibration"][str(prefix)] = {
            "profiles": len(eligible), "letters": len(y), "positives": int(y.sum()),
            "scores": score("error", y, values), "aggregate": aggregate(y, values, stamps),
        }

    # Report matched estimators across preprocessing variants; selection above uses validation only.
    tests = {setting: {"linear", "boosted"} for setting in SETTINGS}
    tests["original_features"].add("original_pooled")
    tests["all_training_text"].update({"chance", "population_key", "personalized_key"})
    tests[selected].add(name)
    with (output / "corrected_predictions.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["setting", "model", "example", "actual", "prediction"])
        for setting, names in tests.items():
            x, y, stamps, rows = fold(verified["test"], setting, lambda row: prepared[setting][id(row)], 2)
            estimates = fitted[setting](x)
            models = {}
            for key in sorted(set(names)):
                values = estimates[key]
                writer.writerows((setting, key, i, label, value) for i, (label, value) in enumerate(zip(y, values)))
                models[key] = score("error", y, values) | {"aggregate": aggregate(y, values, stamps)}
            result["test"][setting] = {"letters": len(y), "positives": int(y.sum()),
                                       "timing_labels": sum(t is not None for _, _, t in rows), "scores": models}
    (output / "improvements.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"selected": result["selection"], "test": result["test"]}, indent=2))


if __name__ == "__main__":
    main()
