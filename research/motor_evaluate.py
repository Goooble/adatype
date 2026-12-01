"""Verify generated streams, train timing models, and measure held-out timing fidelity."""
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from random import Random
from statistics import mean

import joblib
import numpy as np
from scipy.stats import wasserstein_distance
from sklearn.linear_model import Ridge

from motor_simulator import COUNTS, PROMPTS
from motor_timing import GAPS, OUTPUT, split_for
from simulator import profiles, simulate


def examples(people):
    for person, blocks in people.items():
        for block in blocks:
            for index in range(4, len(block)):
                past = block[index - 4:index]
                holds, gaps = np.log(np.asarray(past)).T
                yield (person, [gaps[-1], gaps.mean(), gaps.std(), holds.mean()], block[index][1])


def model_scores(rows, model, pooled):
    people, points, labels = zip(*rows)
    estimates = {"old_constant_230": np.full(len(labels), 230.0),
                 "population_median": np.full(len(labels), pooled),
                 "recent_geometric_mean": np.exp(np.asarray(points)[:, 1]),
                 "ridge": np.exp(model.predict(points))}
    # Four-event geometric mean is a robust-to-scale recent-history baseline.
    result = {}
    for name, predicted in estimates.items():
        errors = defaultdict(list)
        for person, error in zip(people, np.abs(np.asarray(labels) - predicted)):
            errors[person].append(float(error))
        result[name] = {"participant_balanced_mae_ms": mean(map(mean, errors.values())),
                        "observations": len(labels), "participants": len(errors)}
    return result


def train_timing(mendeley, neuro):
    result = {}
    for gap in map(str, GAPS):
        groups = {split: {} for split in COUNTS}
        for person, blocks in mendeley[gap].items():
            groups[split_for(person)][person] = blocks
        train = list(examples(groups["train"]))
        persons, points, labels = zip(*train)
        counts = defaultdict(int)
        for person in persons:
            counts[person] += 1
        model = Ridge(alpha=1).fit(points, np.log(labels), sample_weight=[1 / counts[p] for p in persons])
        pooled = float(np.median([np.median([gap for block in blocks for _, gap in block])
                                  for blocks in groups["train"].values()]))
        validation = model_scores(list(examples(groups["validation"])), model, pooled)
        chosen = min(validation, key=lambda name: validation[name]["participant_balanced_mae_ms"])
        result[gap] = {"selected_on_validation": chosen, "validation": validation,
                       "mendeley_test": model_scores(list(examples(groups["test"])), model, pooled),
                       "neuroqwerty_external": model_scores(list(examples(neuro[gap])), model, pooled)}
        if gap == "2000":
            joblib.dump({"ridge": model, "pooled": pooled, "selected": chosen,
                         "features": ["log_previous_gap", "mean_log_gaps", "sd_log_gaps", "mean_log_holds"]},
                        OUTPUT / "timing-model.joblib")
    return result


def read_verified(split, manifest):
    digest = sha256()
    with (OUTPUT / f"{split}.jsonl").open("rb") as stream:
        for line in stream:
            digest.update(line)
            yield json.loads(line)
    if digest.hexdigest() != manifest["splits"][split]["sha256"]:
        raise ValueError(f"Simulation split checksum mismatch: {split}")


def replay(events):
    text, down = [], set()
    previous = 0
    for time, action, key, repeat, _ in events:
        physical = key.lower()
        if time < previous or action not in {"up", "down"}:
            raise ValueError("Invalid event order")
        previous = time
        if action == "up":
            down.remove(physical)
        else:
            if (physical in down) != repeat:
                raise ValueError("Invalid key repeat state")
            down.add(physical)
            if key == "Backspace":
                if text:
                    text.pop()
            elif key != "Shift":
                text.append(key)
    if down:
        raise ValueError("Unreleased keys")
    return "".join(text)


def fidelity(mendeley, neuro, manifest):
    new, old = defaultdict(list), defaultdict(list)
    profiles_seen, donors_seen = set(), set()
    opportunities, injections = Counter(), Counter()
    for split in COUNTS:
        split_profiles, donors, scored = set(), set(), 0
        seen_prompts = defaultdict(set)
        for row in read_verified(split, manifest):
            if replay(row["events"]) != " ".join(word["final"] for word in row["words"]):
                raise ValueError("Generated events do not reconstruct the submitted text")
            if row["target"] not in PROMPTS[split]:
                raise ValueError("Synthetic prompt split mismatch")
            rate = row["rate"]
            opportunities[rate] += row["error_opportunities"]
            injections[rate] += len(row["injected"])
            profile = row["profile"]
            if row["target"] in seen_prompts[profile]:
                raise ValueError("Calibration and evaluation prompts must be distinct within a synthetic profile")
            seen_prompts[profile].add(row["target"])
            split_profiles.add(profile)
            donors.add(row["donor"])
            scored += 1
            if split == "test" and row["rate"] == 0:
                physical = row["physical"]
                new[profile].extend((hold, ts - prev[0]) for prev, (ts, hold) in zip(physical, physical[1:]))
                baseline = profiles(profile, 1, hold=102, latency=230)[0]
                trial = simulate(row["target"], replace(baseline, severity=0), row["trial"])
                old[profile].extend((o["hold"], o["latency"]) for o in trial["observations"][1:])
        if split_profiles & profiles_seen or donors & donors_seen or any(split_for(p) != "train" for p in donors):
            raise ValueError("Synthetic profiles or timing donors leak across splits")
        if len(split_profiles) != COUNTS[split] or scored != manifest["splits"][split]["trials"]:
            raise ValueError("Unexpected synthetic trial count")
        profiles_seen.update(split_profiles)
        donors_seen.update(donors)

    def balanced(group):
        rng = Random(42)
        return np.asarray([value for values in group.values() for value in rng.choices(values, k=150)])

    def flatten(group):
        return balanced({person: [pair for block in blocks for pair in block] for person, blocks in group.items()})

    motor = flatten({p: rows for p, rows in mendeley["2000"].items() if split_for(p) == "test"})
    external = flatten(neuro["2000"])
    datasets = {"legacy_simulator": balanced(old), "motor_simulator": balanced(new)}
    result = {"verified_trials": sum(row["trials"] for row in manifest["splits"].values()),
              "zero_error_test_profiles": len(new), "quantiles_ms": {}, "wasserstein_ms": {},
              "injection_check": {str(rate): {"events": injections[rate], "opportunities": n,
                                            "realized_rate": injections[rate] / n}
                                  for rate, n in sorted(opportunities.items()) if n}}
    if injections[0]:
        raise ValueError("Zero-error scenarios emitted injected errors")
    observed = {"mendeley_test": motor, "neuroqwerty_external": external}
    quantities = ("hold", "interkey")
    for name, samples in (datasets | observed).items():
        result["quantiles_ms"][name] = {key: np.quantile(samples[:, i], [.1, .5, .9]).tolist()
                                       for i, key in enumerate(quantities)}
    for label, reference in observed.items():
        result["wasserstein_ms"][label] = {
            name: {key: float(wasserstein_distance(samples[:, i], reference[:, i]))
                   for i, key in enumerate(quantities)}
            for name, samples in datasets.items()
        }
    return result


def main():
    mendeley, neuro = [json.loads((OUTPUT / f"{source}.json").read_text())["gaps"]
                       for source in ("mendeley", "neuroqwerty")]
    manifest = json.loads((OUTPUT / "simulation-manifest.json").read_text())
    result = {"fidelity": fidelity(mendeley, neuro, manifest), "timing": train_timing(mendeley, neuro)}
    (OUTPUT / "timing-evaluation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(OUTPUT / "timing-evaluation.json")


if __name__ == "__main__":
    main()
