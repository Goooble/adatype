"""Versioned offline simulator CLI. Run with PYTHONPATH=backend:research."""
import argparse
from collections import defaultdict
from hashlib import file_digest, sha256
from itertools import pairwise
import json
from pathlib import Path
from random import Random
import re
import subprocess
from urllib.request import urlopen

from motor_v2_sources import aalto_records, json_rows, mendeley_reference, neuro_records

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
PROCESSED = ROOT / "data/processed"
DEFAULT_OUT = PROCESSED / "motor_v2"
ONLINE = "CoNLL_2020_Online_English.csv"
SIDE_CARS = {
    "online_english_fold_all.csv": (
        "5fad3d03efc18a00a0007e63", "080cc658784c99d0b16f00647550cd5b35081e0d738ff082472f8c67346b42b9",
    ),
    "MedicationInfo.csv": (
        "5fad3ceeb07c3000890d7ade", "bf68e035709729a6b0178c3a502eafce4233891a08c33fcd96abc2b08b500936",
    ),
}
ONLINE_SHA = "db2166b5211b359c0bea4fb3057d8a41fecfbc98057fdc23c2f8fbe946984403"
VERSION = 2
SEED = 702
STRESS_PROFILES = 16
SCENARIOS = ("low_error", "high_error", "variable", "clean", "bounce_fast", "bounce_overlap",
             "bounce_slow", "key_invariant", "enriched", "os_repeat")
TRANSLATE = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def seed_for(*parts):
    return int.from_bytes(sha256(":".join(map(str, parts)).encode()).digest()[:8], "big")


def write_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def write_rows(path, rows):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w") as output:
        for row in rows:
            output.write(json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text())


def sidecar(raw, out, filename, provided):
    member, expected = SIDE_CARS[filename]
    path = provided or raw / filename
    if not path.exists() and provided is None:
        path = out / filename
        if not path.exists():
            url = "https://files.de-1.osf.io/v1/resources/ean63/providers/osfstorage/" + member
            with urlopen(url, timeout=30) as response:
                data = response.read()
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"Unexpected SHA-256 for {filename}")
            path.write_bytes(data)
    if digest(path) != expected:
        raise ValueError(f"Unexpected SHA-256 for {filename}: {path}")
    return path


def online_audit(args):
    from motor_v2_data import audit, load

    csv_path = args.raw / ONLINE
    if digest(csv_path) != ONLINE_SHA:
        raise ValueError(f"Unexpected SHA-256 for {csv_path}")
    folds = sidecar(args.raw, args.out, "online_english_fold_all.csv", args.folds)
    meds = sidecar(args.raw, args.out, "MedicationInfo.csv", args.medication)
    rows = load(csv_path, folds, meds)
    write_rows(args.out / "online.jsonl", rows)
    capability = {
        "online_english": "Training and held-out matched copy-typing; interpolated paired times",
        "mendeley": "Supplementary hold/gap reference; no individual key or prompt",
        "tappy": "All 266 timing IDs overlap Mendeley; no independent evaluation",
        "neuroqwerty": "External timing; individual key but no released copy target",
        "aalto": "General desktop/laptop QWERTY replay; no motor cohort",
    }
    hashes = {ONLINE: ONLINE_SHA, folds.name: digest(folds), meds.name: digest(meds)}
    for relative in ("mendeley/timing.zip", "tappy/Archived-Data.zip", "nqmitcsxpd/neuroQWERTY.zip", "aalto.zip"):
        path = args.raw / relative
        if path.exists():
            hashes[relative] = digest(path)
    write_json(args.out / "audit.json", {"version": VERSION, "sources": hashes, "capability": capability,
                                       "online": audit(rows), "online_records_sha256": digest(args.out / "online.jsonl")})


def fit(args):
    from motor_v2_data import fit as estimate

    audited = read_json(args.out / "audit.json")
    path = args.out / "online.jsonl"
    if digest(path) != audited["online_records_sha256"]:
        raise ValueError("Online English records changed since audit")
    development = [row for row in json_rows(path) if row["split"] in {"fit", "dev"}]
    result = estimate(development, seed=args.seed)
    write_json(args.out / "fit.json", result)
    register = {
        "source": ONLINE, "source_sha256": ONLINE_SHA, "source_interpolated": True,
        "categories": {
            "hold_and_gap_blocks": "Direct measured or interpolated paired timing on Online English",
            "same_key": "Inferred intentional proxy from surviving target doubles",
            "errors_and_repairs": "Inferred from unique alignments and anchored repair episodes",
            "device_repeat_and_bounce": "Explicit stress assumptions; no verified hardware labels",
            "user_response_and_learning": "Outside empirical simulator",
        },
        "donor_support": {person: {"blocks": len(row.get("blocks", [])), "same_key": len(row.get("same_key", [])),
                                   "rate": row.get("rate"), "repair_rate": row.get("repair_rate")}
                          for person, row in result["donors"].items()},
        "heldout_seen_during_fit": False,
        "details": {key: value for key, value in result.items()
                    if key not in {"donors", "pooled", "pooled_by_cohort"}},
    }
    write_json(args.out / "evidence.json", register)


def paired_panels(rows):
    panels = defaultdict(lambda: defaultdict(list))
    for row in rows:
        panels[row["split"], row["cohort"]][row["person"]].append(row)
    return panels


def donor_pool(model, cohort):
    return [row for row in model["donors"].values() if row.get("cohort") == cohort and row.get("blocks")]


def enriched_prompts(prompts):
    anchors = ("letter", "bookkeeper", "coffee", "committee", "balloon", "access", "address", "success")
    return [f"{first} {second} {prompt}" for first, second, prompt in
            zip(anchors * 2, tuple(reversed(anchors)) * 2, prompts * 2)]


def generate_panels(rows, model, run_config, seed):
    from motor_v2_sim import generate, verify

    panels = paired_panels(row for row in rows if row["split"] in {"dev", "test_familiar", "test_unseen"}
                          and row["status"] == "verified")
    for (split, cohort), people in sorted(panels.items()):
        donors = donor_pool(model, cohort)
        if not donors:
            raise ValueError(f"No fitting donors for {cohort}")
        pooled = model.get("pooled_by_cohort", {}).get(cohort, model["pooled"])
        for person, trials in sorted(people.items()):
            profile = sha256(f"motor-v2:matched:{person}".encode()).hexdigest()[:20]
            rng = Random(seed_for(seed, "matched", cohort, person))
            donor = rng.choice(donors) | {"pooled": pooled}
            for index, trial in enumerate(trials):
                prompt = trial["target"].translate(TRANSLATE)
                made = generate(prompt, donor, seed_for(seed, profile, trial["attempt"]), "typical", run_config)
                verify(made)
                yield made | {"person": profile, "attempt": index, "match": trial["attempt"], "cohort": cohort,
                              "split": split, "scenario": "typical", "status": "verified"}

    donors = donor_pool(model, "parkinsons")
    prompts = list(dict.fromkeys(row["target"].translate(TRANSLATE) for row in rows if row["split"] == "test_familiar"))
    if not prompts:
        raise ValueError("No familiar final prompts")
    prompts = sorted(prompts)
    rate_donors = [donor for donor in donors if donor.get("rate") is not None]
    scripts = {"low_error": sorted(rate_donors, key=lambda item: item["rate"]),
               "high_error": sorted(rate_donors, key=lambda item: -item["rate"]),
               "variable": sorted(donors, key=donor_variability, reverse=True)}
    for number in range(STRESS_PROFILES):
        base = Random(seed_for(seed, "stress", number)).choice(donors)
        offsets = sample_prompts(prompts, number)
        for scenario in SCENARIOS:
            population = scripts.get(scenario)
            chosen = population[number % max(1, len(population) // 4)] if population else base
            donor = chosen | {"pooled": model["pooled"]}
            menu = enriched_prompts(offsets) if scenario == "enriched" else offsets
            for index, prompt in enumerate(menu):
                physical_scenario = "typical" if scenario in scripts else scenario
                made = generate(prompt, donor, seed_for(seed, "probe", number, index), physical_scenario, run_config)
                verify(made)
                yield made | {"person": f"{scenario}-{number:03}", "attempt": index, "cohort": "parkinsons",
                              "split": "scenario", "scenario": scenario, "status": "verified"}


def sample_prompts(prompts, number):
    return [prompts[(number + i) % len(prompts)] for i in range(max(len(prompts), 12))]


def donor_variability(donor):
    gaps = sorted(gap for block in donor["blocks"] for _, gap in block)
    return gaps[int(.9 * (len(gaps) - 1))] - gaps[int(.1 * (len(gaps) - 1))] if gaps else 0


def input_hashes(out):
    return {name: digest(out / name) for name in ("audit.json", "online.jsonl", "fit.json", "evidence.json")}


def source_hashes():
    names = sorted((ROOT / "research").glob("motor_v2*.py"))
    names += [ROOT / "research/motor_v2_bounce.mjs", ROOT / "frontend/src/bounce.ts",
              ROOT / "backend/bounce.py", ROOT / "backend/practice.py", ROOT / "backend/typing_model.py",
              ROOT / "backend/practice-priors.json", ROOT / "research/week78_evaluation.py"]
    priors = PROCESSED / "runtime-priors.json"
    if priors.exists():
        names.append(priors)
    return {str(path.relative_to(ROOT)): digest(path) for path in names if not path.name.startswith("test_")}


def generate(args):
    from motor_v2_sim import DEFAULT_CONFIG
    from dataclasses import asdict
    from bounce import config as bounce_config

    config = DEFAULT_CONFIG | (read_json(args.config) if args.config else {})
    model = read_json(args.out / "fit.json")
    online = list(json_rows(args.out / "online.jsonl"))
    output = args.out / "generated.jsonl"
    write_rows(output, generate_panels(online, model, config, args.seed))
    write_json(args.out / "freeze.json", {
        "version": VERSION, "seed": args.seed, "config": config, "inputs": input_hashes(args.out),
        "bounce_policy": [asdict(value) if not isinstance(value, int) else value for value in bounce_config()],
        "sources": source_hashes(), "generated_sha256": digest(output), "stress_profiles": STRESS_PROFILES,
        "v1_frozen_manifest_sha256": digest(ROOT / "research/motor-first-frozen.sha256"),
    })


def verify_freeze(out):
    from dataclasses import asdict
    from bounce import config as bounce_config

    lock = read_json(out / "freeze.json")
    policy = [asdict(value) if not isinstance(value, int) else value for value in bounce_config()]
    if (policy != lock["bounce_policy"] or input_hashes(out) != lock["inputs"] or source_hashes() != lock["sources"]
            or digest(out / "generated.jsonl") != lock["generated_sha256"]):
        raise ValueError("Frozen evaluation inputs changed. Review the changes and rerun generate.")
    return lock


def external_rows(raw):
    mendeley = PROCESSED / "motor_first/mendeley.json"
    audit = PROCESSED / "verification/aalto_event_audit.jsonl"
    imports = PROCESSED / "aalto.jsonl"
    metadata = raw / "aalto/Keystrokes/files/metadata_participants.txt"
    neuro = raw / "nqmitcsxpd/neuroQWERTY.zip"
    comparison = {}
    if neuro.exists():
        comparison["neuroqwerty_parkinsons"] = [row for row in neuro_records(neuro) if row["cohort"] == "parkinsons"]
    if mendeley.exists():
        comparison["mendeley"] = list(mendeley_reference(mendeley))
    if all(path.exists() for path in (audit, imports, metadata)):
        comparison["aalto"] = list(aalto_records(audit, imports, metadata))
    return comparison


def historical(args):
    from bounce_evaluate import evaluate as bounce_v1

    subprocess.run(["sha256sum", "-c", "research/motor-first-frozen.sha256"],
                   cwd=ROOT, check=True, capture_output=True, text=True)
    root = PROCESSED / "motor_first"
    return {split: bounce_v1(root / f"{split}.jsonl", 50, 4) for split in ("validation", "test")}


def matched_v1(rows, seed):
    """Historical algorithm on the same audited PD stimuli, with its original timing and error grid."""
    from motor_simulator import FAMILIES, GRID, donor_groups, select_donor, simulate

    bank = read_json(PROCESSED / "motor_first/mendeley.json")["gaps"]["2000"]
    donors = donor_groups(bank)["test"]
    assigned = {}
    for row in rows:
        if row["cohort"] != "parkinsons":
            continue
        person = row["person"]
        if person not in assigned:
            rng = Random(seed_for(seed, "matched-v1", person))
            family, rate, repair = rng.choice(FAMILIES), rng.choice(GRID), rng.choice((0, .5, .9))
            _, blocks = select_donor(rng, donors, family)
            assigned[person] = family, rate, repair, blocks
        family, rate, repair, blocks = assigned[person]
        target = row["target"].translate(TRANSLATE)
        result = simulate(target, blocks, family, rate, Random(seed_for(seed, "matched-v1", row["attempt"])), repair)
        yield {"person": person, "cohort": row["cohort"], "target": target, "status": "verified",
               "raw_text": " ".join(word["initial"] for word in result["words"]),
               "final_text": " ".join(word["final"] for word in result["words"]),
               "events": [{"ms": time, "kind": kind, "key": key, "repeat": repeat}
                          for time, kind, key, repeat, _ in result["events"]]}


def validate(args):
    from motor_v2_validate import validate as fidelity

    lock = verify_freeze(args.out)
    online = list(json_rows(args.out / "online.jsonl"))
    generated = list(json_rows(args.out / "generated.jsonl"))
    development = [row for row in online if row["split"] == "dev" and row["status"] == "verified"]
    results = {}
    for split in ("dev", "test_familiar", "test_unseen"):
        for cohort in ("parkinsons", "control"):
            matches = [row for row in online if row["split"] == split and row["cohort"] == cohort
                       and row["status"] == "verified"]
            synthetic = [row for row in generated if row["split"] == split and row["cohort"] == cohort]
            reference = [row for row in development if row["cohort"] == cohort]
            panel = f"{split}_{cohort}"
            external = external_rows(args.raw) if split == "test_familiar" and cohort == "parkinsons" else None
            directory = args.out / "plots" / panel
            results[panel] = fidelity(matches, synthetic, reference, directory, external=external, seed=lock["seed"])
            if split != "dev" and cohort == "parkinsons":
                results[panel + "_v1"] = fidelity(matches, list(matched_v1(matches, lock["seed"])),
                                                   reference, None, seed=lock["seed"])
    write_json(args.out / "validation.json", {"freeze_sha256": digest(args.out / "freeze.json"),
                                             "panels": results, "historical_bounce": historical(args)})


def add_events(row):
    from motor_v2_eval import code_for

    events = []
    for index, (key, down, up) in enumerate(row["strokes"]):
        for kind, stamp in (("down", down), ("up", up)):
            events.append({"id": f"{index}-{kind}", "kind": kind, "ms": stamp, "key": key,
                           "code": code_for(key), "repeat": False})
    return row | {"events": sorted(events, key=lambda event: (event["ms"], event["kind"] != "up"))}


def difficult_transitions(rows):
    gaps = defaultdict(list)
    for row in rows:
        keys = [(event["key"].lower(), event["ms"]) for event in row["events"] if event["kind"] == "down"]
        for (a, t), (b, u) in pairwise(keys):
            if re.fullmatch("[a-z]{2}", a + b) and 15 <= u - t <= 2000:
                gaps[a + b].append(u - t)
    pooled = sorted((sorted(values)[len(values) // 2], key) for key, values in gaps.items() if len(values) >= 20)
    return {key for _, key in pooled[int(.75 * len(pooled)):]}


def evaluate(args):
    from motor_v2_eval import (BrowserBounce, adaptive_comparison, bounce_comparison,
                               correction_comparison, prediction_comparison, unigram_predictor)

    verify_freeze(args.out)
    freeze = digest(args.out / "freeze.json")
    if read_json(args.out / "validation.json")["freeze_sha256"] != freeze:
        raise ValueError("Validate this frozen run before evaluating assistance")
    online = list(json_rows(args.out / "online.jsonl"))
    generated = list(json_rows(args.out / "generated.jsonl"))
    fitted = [row for row in online if row["split"] == "fit" and row["status"] == "verified"]
    real = [row for row in online if row["split"] in {"test_familiar", "test_unseen"} and row["status"] == "verified"]
    panels = defaultdict(lambda: defaultdict(list))
    unreliable = {row["person"] for row in online if row.get("chronology_ambiguous")}
    for row in sorted(real, key=lambda item: (item["person"], item["chronology_index"])):
        suffix = "_chronology_unknown" if row["person"] in unreliable else ""
        panels["real_" + row["cohort"] + suffix][row["person"]].append(row)
    for row in generated:
        if row["split"] != "dev":
            panels[("matched_" + row["cohort"]) if row["scenario"] == "typical" else row["scenario"]][row["person"]].append(row)
    with BrowserBounce() as browser:
        bounce = bounce_comparison(panels, browser)
    lexical = {}
    predictor = unigram_predictor(fitted)
    difficult = difficult_transitions(fitted)
    predictions = {}
    for (split, cohort), records in paired_panels(real).items():
        rows = [row for values in records.values() for row in values]
        group = f"{split}_{cohort}"
        lexical[group] = correction_comparison(rows)
        predictions[group] = prediction_comparison(rows, predictor, difficult)
    lexical["generated_matched"] = correction_comparison(
        row for row in generated if row["split"].startswith("test")
    )
    external = external_rows(args.raw)
    if "aalto" in external:
        lexical["aalto_general"] = correction_comparison(map(add_events, external["aalto"]))
    repeated = [event for row in generated if row["scenario"] == "os_repeat"
                for event in row["events"] if event["kind"] == "down" and event.get("repeat")]
    held_stress = {"device_repeat_downs": len(repeated),
                   "letter_repeat_downs_blocked_by_live_rule": sum(
                       bool(re.fullmatch("[A-Za-z]", event["key"])) for event in repeated
                   ), "label_type": "synthetic device-repeat stress; observed intent unknown"}
    write_json(args.out / "evaluation.json", {
        "freeze_sha256": freeze, "bounce": bounce, "held_repeat_stress": held_stress,
        "correction": lexical, "prediction": predictions,
        "adaptive_practice": adaptive_comparison(panels["matched_parkinsons"]),
        "limitations": ["Pointwise correction before later human edits; CER covers scored decision words",
                        "Bounce real labels and reconstructed key codes are proxies",
                        "Adaptive profiles are stationary and prediction savings assume one acceptance key"],
    })


def inspect(args):
    records = json_rows(args.out / ("online.jsonl" if args.real else "generated.jsonl"))
    for row in records:
        if args.scenario and row.get("scenario") != args.scenario:
            continue
        if args.attempt and str(row["attempt"]) != args.attempt:
            continue
        if args.person and row["person"] != args.person:
            continue
        previous = None
        held = {}
        intervals = []
        for event in row["events"]:
            code = event.get("code") or event["key"]
            if event["kind"] == "down" and not event.get("repeat"):
                held[code] = event["ms"]
                if previous is not None:
                    intervals.append({"id": event.get("id"), "down_to_down_ms": event["ms"] - previous})
                previous = event["ms"]
            elif event["kind"] == "up" and code in held:
                intervals.append({"id": event.get("id"), "hold_ms": event["ms"] - held.pop(code)})
        print(json.dumps(row | {"derived_intervals": intervals}, indent=2, allow_nan=False))
        return
    raise ValueError("No matching attempt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--raw", type=Path, default=RAW)
    parser.add_argument("--seed", type=int, default=SEED)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("audit")
    command.add_argument("--folds", type=Path)
    command.add_argument("--medication", type=Path)
    commands.add_parser("fit")
    command = commands.add_parser("generate")
    command.add_argument("--config", type=Path)
    commands.add_parser("validate")
    commands.add_parser("evaluate")
    command = commands.add_parser("inspect")
    command.add_argument("--real", action="store_true")
    command.add_argument("--person")
    command.add_argument("--attempt")
    command.add_argument("--scenario")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    entrypoints = {"audit": online_audit, "fit": fit, "generate": generate, "validate": validate,
                   "evaluate": evaluate, "inspect": inspect}
    entrypoints[args.command](args)
    if args.command != "inspect":
        print(f"{args.command} complete in {args.out}")


if __name__ == "__main__":
    main()
