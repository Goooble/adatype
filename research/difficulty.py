"""Train and evaluate typing difficulty with chronological user histories."""
from collections import Counter, defaultdict
from math import log1p
from statistics import median, pstdev

from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, median_absolute_error

from typing_model import POSITIONS, align


def calibration(exposures, errors, timing, key, previous):
    pair = previous + key
    return [log1p(exposures[key]), (errors[key] + .5) / (exposures[key] + 5),
            log1p(exposures[pair]), (errors[pair] + .5) / (exposures[pair] + 5),
            median(timing.get(pair, [180])) / 1000]


def feature_vector(key, previous, exposures, errors, timing, holds=None):
    y, x = POSITIONS.get(key, (-1, -1))
    py, px = POSITIONS.get(previous, (-1, -1))
    base = [y, x, py, px, abs(x - px), abs(y - py), *calibration(exposures, errors, timing, key, previous)]
    if holds is not None:
        intervals = timing.get(previous + key, ())[-12:]
        base.extend([median(holds.get(key, [100])[-12:]) / 1000,
                     pstdev(intervals) / 1000 if len(intervals) > 1 else 0])
    return base


def features(trials, calibration_trials=None, extended=False):
    result = []
    history = defaultdict(lambda: (Counter(), Counter(), defaultdict(list), defaultdict(list)))
    exposure = Counter()
    for identity, observations in trials:
        counts, errors, timings, holds = history[identity]
        if calibration_trials is None or exposure[identity] >= calibration_trials:
            for item in observations:
                key, previous = item["key"], item["previous"]
                if key in POSITIONS:
                    result.append((feature_vector(key, previous, counts, errors, timings, holds if extended else None),
                                   int(item["error"]), item["latency"]))
        if calibration_trials is not None and exposure[identity] >= calibration_trials:
            continue
        exposure[identity] += 1
        # Features use earlier trials. Evaluation profiles freeze after calibration.
        for item in observations:
            key, pair = item["key"], item["previous"] + item["key"]
            counts.update([key])
            if item.get("hold") is not None:
                holds[key].append(item["hold"])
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
    keys = [(key, press, release) for key, press, release in row["events"] if key in POSITIONS]
    key_positions = [index for index, key in enumerate(observed) if key in POSITIONS]
    times, holds = {}, {}
    if [key for key, _, _ in keys] == [observed[index] for index in key_positions]:
        for position, (_, press, release) in zip(key_positions, keys):
            if 0 <= release - press <= 5000:
                holds[position] = release - press
        for i in range(1, len(keys)):
            delta = keys[i][1] - keys[i - 1][1]
            if 15 <= delta <= 3000:
                times[key_positions[i]] = delta
    previous, position = "", 0
    for index, (wanted, typed) in enumerate(steps):
        if wanted:
            yield {"key": wanted[0], "previous": previous, "error": wanted != typed,
                   "latency": times.get(position) if index in eligible else None,
                   "hold": holds.get(position) if index in eligible else None}
            previous = wanted[-1]
        position += len(typed)


def training_matrix(rows, output):
    selected = [row for row in rows if row[output] is not None]
    x = [row[0] for row in selected]
    y = [row[output] for row in selected]
    return x, y


FEATURE_NAMES = (
    "key_row", "key_column", "previous_row", "previous_column", "horizontal_distance",
    "vertical_distance", "key_log_exposures", "key_error_rate", "pair_log_exposures",
    "pair_error_rate", "pair_median_latency_seconds",
)
EXTENDED_FEATURE_NAMES = FEATURE_NAMES + ("recent_key_median_hold_seconds", "recent_pair_latency_stddev_seconds")


def model_results(data, destination, selected_models=None):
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
                return [row[9] if output == 1 else 1000 * row[10] for row in points]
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
        if selected_models is not None:
            selected_models[description] = {"name": winner, "estimator": models.get(winner)}
            if output == 1:
                predictions = predict(winner, test_x)
                bins = []
                for start in range(10):
                    pairs = [(label, value) for label, value in zip(test_y, predictions)
                             if min(9, int(value * 10)) == start]
                    if pairs:
                        bins.append({"count": len(pairs), "observed_error_rate": sum(y for y, _ in pairs) / len(pairs),
                                     "predicted_error_rate": float(sum(p for _, p in pairs) / len(pairs))})
                summary[description]["test_calibration"] = bins
        if destination is not None:
            neutral = [feature_vector(key, previous, Counter(), Counter(), {})
                       for previous in POSITIONS for key in POSITIONS]
            destination[description] = {a + b: round(float(value), 5)
                                        for (a, b), value in zip(((a, b) for a in POSITIONS for b in POSITIONS),
                                                                 predict(winner, neutral))}
    return summary
