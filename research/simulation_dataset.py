"""Generate reproducible synthetic typing datasets and their split manifest."""
import argparse
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json

from import_data import ROOT, normalize
from phrases import PHRASES
from simulator import profiles, simulate

SPLITS = ("train", "validation", "test")


def simulation_inputs(counts=(64, 16, 24)):
    york = ROOT / "raw" / "phrases2.txt"
    held_out = tuple(normalize(line) for line in york.read_text(encoding="utf-8-sig").splitlines()[:30]
                     if line.strip()) if york.exists() else PHRASES[17:]
    prompts = dict(zip(SPLITS, (PHRASES[:12], PHRASES[12:17], held_out)))
    prompt_sets = {split: set(map(normalize, bank)) for split, bank in prompts.items()}
    if any(not bank for bank in prompt_sets.values()) or any(
        prompt_sets[a] & prompt_sets[b] for i, a in enumerate(SPLITS) for b in SPLITS[i + 1:]
    ):
        raise ValueError("Synthetic prompts must be present and disjoint by split")
    timing_file = ROOT / "processed" / "timing-audit.json"
    timing = json.loads(timing_file.read_text()) if timing_file.exists() else {}
    distributions = timing.get("tappy", {}).get("distributions", {})
    hold = distributions.get("hold_ms", {}).get("median", 90)
    latency = distributions.get("latency_ms", {}).get("median", 185)
    groups = {
        split: profiles(301 + index, count, offset=1000 * index, hold=hold, latency=latency,
                        stress=split == "test")
        for index, (split, count) in enumerate(zip(SPLITS, counts))
    }
    return prompts, groups, timing, hold, latency


def generate_trials(split, bank, population, trials):
    for profile in population:
        for index in range(trials):
            target = bank[(index + profile.id) % len(bank)]
            seed = 10000 * profile.id + index
            yield profile.id, simulate(target, profile, seed, alternative=split == "test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials-per-profile", type=int, default=8, choices=range(3, 301),
                        metavar="3..300")
    parser.add_argument("--profiles", type=int, nargs=3, metavar=("TRAIN", "VALIDATION", "TEST"),
                        default=(64, 16, 24))
    args = parser.parse_args()
    if any(not 1 <= count <= 1000 for count in args.profiles):
        parser.error("Each split must contain 1–1000 profiles")
    output = ROOT / "processed" / "synthetic"
    output.mkdir(parents=True, exist_ok=True)
    prompts, groups, _, hold, latency = simulation_inputs(args.profiles)
    manifest = {"version": 2, "hold_ms": hold, "latency_ms": latency,
                "trials_per_profile": args.trials_per_profile, "splits": {}}
    for split in SPLITS:
        filename = f"{split}.jsonl"
        temporary = output / f"{filename}.tmp"
        errors, digest, count = Counter(), sha256(), 0
        with temporary.open("wb") as stream:
            for position, (identity, trial) in enumerate(
                generate_trials(split, prompts[split], groups[split], args.trials_per_profile)
            ):
                payload = {"profile_id": identity, "trial_index": position % args.trials_per_profile, **trial}
                line = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
                stream.write(line)
                digest.update(line)
                errors.update(edit["kind"] for edit in trial["injected"])
                count += 1
        temporary.replace(output / filename)
        manifest["splits"][split] = {
            "file": filename, "sha256": digest.hexdigest(), "trials": count,
            "profiles": [asdict(profile) for profile in groups[split]],
            "prompt_hashes": [sha256(normalize(prompt).encode()).hexdigest() for prompt in prompts[split]],
            "generator": "clustered" if split == "test" else "independent",
            "injected_events": dict(errors),
        }
    temporary = output / "manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    temporary.replace(output / "manifest.json")
    print(output / "manifest.json")


if __name__ == "__main__":
    main()
