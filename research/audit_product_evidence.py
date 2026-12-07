"""Read-only split audit and matched correction check for a clean installation."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
from random import Random

from motor_simulator import FAMILIES, simulate
from motor_timing import split_for
from typing_model import DEMO_LANGUAGE
from week78_evaluation import (
    SCENARIOS,
    describe_correction,
    make_predictions,
    paired_ratio,
    panels,
    read_priors,
    score_correction,
)


def split_audit(processed, bank):
    run = processed / "motor_first"
    manifest = json.loads((run / "simulation-manifest.json").read_text())
    if sha256((run / "mendeley.json").read_bytes()).hexdigest() != manifest["empirical_bank_sha256"]:
        raise ValueError("Timing donor bank differs from the frozen manifest")
    identities, results = {}, {}
    for split in ("train", "validation", "test"):
        counts, dossiers, digest = Counter(), defaultdict(list), sha256()
        with (run / f"{split}.jsonl").open("rb") as stream:
            for line in stream:
                digest.update(line)
                row = json.loads(line)
                dossiers[row["profile"]].append(row)
        info = manifest["splits"][split]
        if digest.hexdigest() != info["sha256"] or len(dossiers) != info["profiles"]:
            raise ValueError(f"{split} content differs from the frozen manifest")
        donors, prompts = set(), set()
        calibration = manifest["calibration_trials"]
        for rows in dossiers.values():
            donor = rows[0]["donor"]
            donors.add(donor)
            prompts.update(row["target"].casefold() for row in rows)
            if ([row["trial"] for row in rows] != list(range(manifest["trials_per_profile"])) or
                    {row["donor"] for row in rows} != {donor} or donor not in bank or
                    split_for(donor) != "train" or split_for("synthetic:" + donor) != split):
                raise ValueError(f"{split} contains invalid donor or trial ordering")
            counts["calibration_profiles_with_wrong_word"] += any(
                word["initial"] != word["target"] for row in rows[:calibration] for word in row["words"]
            )
            for row in rows[calibration:]:
                counts["analysis_words"] += len(row["words"])
                counts["analysis_wrong_words"] += sum(word["initial"] != word["target"] for word in row["words"])
        identities[split] = (set(dossiers), donors, prompts)
        results[split] = dict(counts) | {"profiles": len(dossiers), "donors": len(donors), "prompts": len(prompts)}
    for (a, left), (b, right) in combinations(identities.items(), 2):
        if any(x & y for x, y in zip(left, right, strict=True)):
            raise ValueError(f"Frozen synthetic profile, donor, or prompt overlap between {a} and {b}")
    return results


def installation_check(processed, bank):
    partition, seed = SCENARIOS["evaluation"]
    donors = [blocks for person, blocks in sorted(bank.items()) if split_for(person) == partition]
    Random(seed).shuffle(donors)
    _, probes = panels("evaluation")
    bundled = make_predictions(DEMO_LANGUAGE, None, .18)
    legacy_prior = make_predictions(*read_priors(processed / "runtime-priors.json"))
    variants = {"bundled_defaults": bundled, "optional_runtime_priors": legacy_prior}
    collected = defaultdict(list)
    for i, blocks in enumerate(donors):
        profiles = {name: Counter() for name in (*variants, "off")}
        family = FAMILIES[i % len(FAMILIES)]
        rate = (.02, .05, .10)[(i // len(FAMILIES)) % 3]
        repair = (0, .5, .9)[(i + i // 18) % 3]
        for prompt in probes:
            row = simulate(prompt, blocks, family, rate, Random(f"{seed}:{i}:probe:{prompt}"), repair)
            for name, predict in variants.items():
                counts = score_correction(row, predict, {}, False)
                profiles[name].update(counts["pooled"])
            profiles["off"].update(counts["off"])
        for name, totals in profiles.items():
            collected[name].append(totals)
    return {
        "profiles": len(donors),
        "probes_per_profile": len(probes),
        "correction_metrics": {name: describe_correction(sum(items, Counter())) for name, items in collected.items()},
        "bundled_minus_optional_prior": paired_ratio(
            collected["bundled_defaults"], collected["optional_runtime_priors"],
            {"final_cer": ("final_errors", "characters", 100)},
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processed-dir", required=True, type=Path)
    args = parser.parse_args()
    bank = json.loads((args.processed_dir / "motor_first/mendeley.json").read_text())["gaps"]["2000"]
    print(json.dumps({
        "timing_donor_partitions": Counter(map(split_for, bank)),
        "frozen_motor_first": split_audit(args.processed_dir, bank),
        "legacy_installation_comparison": installation_check(args.processed_dir, bank),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
