"""Train standalone Week 4 baselines and score unseen users after calibration."""
import argparse
from collections import Counter
import hashlib
import json

import joblib
import sklearn

from difficulty import EXTENDED_FEATURE_NAMES, features, model_results, real_observations
from import_data import ROOT
from simulation_dataset import SPLITS

CALIBRATION = 2


def read_jsonl(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def verify_synthetic(directory, manifest, split):
    path = directory / f"{split}.jsonl"
    digest, rows = hashlib.sha256(), []
    with path.open("rb") as stream:
        for line in stream:
            digest.update(line)
            rows.append(json.loads(line))
    metadata = manifest["splits"][split]
    if digest.hexdigest() != metadata["sha256"]:
        raise ValueError(f"{path} does not match the recorded SHA-256")
    if len(rows) != metadata["trials"]:
        raise ValueError(f"{path} does not match the recorded trial count")
    return rows


def fit_source(trials, models):
    examples, coverage = {}, {}
    for split in SPLITS:
        rows = trials[split]
        counts = Counter(identity for identity, _ in rows)
        prefix = None if split == "train" else CALIBRATION
        examples[split] = features(rows, calibration_trials=prefix, extended=True)
        coverage[split] = {
            "profiles": len(counts),
            "scored_profiles": sum(n > (prefix or 0) for n in counts.values()),
            "scored_trials": sum(max(0, n - (prefix or 0)) for n in counts.values()),
        }
    return {"coverage": coverage, "models": model_results(examples, None, models)}


def check_disjoint(rows, identity_key):
    for key in (identity_key, "target"):
        sets = [{row[key] for row in rows[split]} for split in SPLITS]
        if any(a & b for i, a in enumerate(sets) for b in sets[i + 1:]):
            raise ValueError(f"Difficulty data has {key} overlap across splits")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic-only", action="store_true")
    args = parser.parse_args()
    processed = ROOT / "processed"
    directory = processed / "synthetic"
    manifest = json.loads((directory / "manifest.json").read_text())
    samples = {split: verify_synthetic(directory, manifest, split) for split in SPLITS}
    check_disjoint(samples, "profile_id")
    models = {"synthetic": {}}
    report = {"scikit_learn_version": sklearn.__version__, "calibration_trials": CALIBRATION, "feature_names": EXTENDED_FEATURE_NAMES,
              "synthetic_manifest_version": manifest["version"],
              "synthetic_sha256": {split: manifest["splits"][split]["sha256"] for split in SPLITS}}
    report["synthetic"] = fit_source({
        split: [(row["profile_id"], row["observations"])
                for row in sorted(samples[split], key=lambda row: (row["profile_id"], row["trial_index"]))]
        for split in SPLITS
    }, models["synthetic"])
    if not args.synthetic_only:
        real = read_jsonl(processed / "aalto.jsonl")
        groups = {split: [row for row in real if row["replay_verified"] and row["split"] == split]
                  for split in SPLITS}
        check_disjoint(groups, "participant")
        models["aalto"] = {}
        report["aalto"] = fit_source({
            split: [(row["participant"], list(real_observations(row)))
                    for row in sorted(groups[split], key=lambda row: (row["participant"], row.get("started_ms") or row["trial"]))]
            for split in SPLITS
        }, models["aalto"])
    for name, result in report.items():
        if name in models and set(result["models"]) != {"error", "latency"}:
            raise RuntimeError(f"{name} does not have enough labeled observations for both outcomes")
    output = processed / "difficulty"
    output.mkdir(exist_ok=True)
    temporary = output / "models.tmp"
    joblib.dump({"feature_names": EXTENDED_FEATURE_NAMES, "models": models}, temporary)
    temporary.replace(output / "models.joblib")
    temporary = output / "evaluation.tmp"
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(output / "evaluation.json")
    print(output / "evaluation.json")


if __name__ == "__main__":
    main()
