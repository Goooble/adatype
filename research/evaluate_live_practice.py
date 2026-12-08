"""Run matched, stationary motor simulations through the live practice API."""
import argparse
from collections import Counter
from contextlib import nullcontext
from dataclasses import asdict, is_dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from fastapi.testclient import TestClient

from adaptive_practice import HISTORY_LIMIT, RECENT_PROMPTS
from bounce import config as bounce_config
from learned_corrector import ready as corrector_ready
from main import app
from practice_words import VOCABULARY_SHA256, WordPool
from store import adaptive_model, database, history, issue_exercise, issued_exercise

from live_practice_metrics import summarize_pairs
from live_practice_sim import DEFAULT_FIT, load_profiles, simulate_attempt, source_metadata
from motor_v2 import digest, seed_for, write_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/live_practice"
API = "/api/v1/profiles"
COHORTS = ("parkinsons", "control")
SCENARIOS = ("typical", "bounce_fast", "os_repeat")
DEFAULT_SEED = 702  # Also used by the frozen motor-v2 reference.
DEFAULT_PROFILES = 16  # Evaluation size, not a clinical sample-size estimate.
DEFAULT_ROUNDS = HISTORY_LIMIT


def json_response(response, status=200):
    if response.status_code != status:
        raise RuntimeError(f"{response.request.method} {response.request.url.path}: "
                           f"expected HTTP {status}, got {response.status_code}: {response.text}")
    if status != 204:
        return response.json()


def create_profile(client, bounce_enabled):
    profile = json_response(client.post(API), 201)["id"]
    if bounce_enabled:
        json_response(client.put(f"{API}/{profile}/bounce-keys", json={"action": "enable"}))
    return profile


def get_prompt(profile, exercise):
    with database() as connection:
        prompt, _ = issued_exercise(connection, profile, exercise)
    if prompt is None:
        raise RuntimeError("The API issued an exercise without storing its assessment data")
    return prompt


def general_control(profile, prompt, avoid):
    """Change the practice block only. Both arms type the same probes."""
    with database() as connection:
        recent = [row["issued"]["text"] for row in history(connection, profile, limit=RECENT_PROMPTS)]
        control = dict(prompt)
        if prompt.get("target"):
            start, end = prompt["spans"][0]
            probe = prompt["text"][start:end]
            recent_words = [word for text in recent for word in text.split()]
            middle = WordPool(avoid, recent_words + probe.split()).general()
            if middle is None or len(middle["practice_words"]) != len(prompt["practice_words"]):
                raise RuntimeError("Could not assemble a same-size general practice block")
            text = " ".join((probe, middle["text"], probe))
            control.update(text=text, practice_words=middle["practice_words"],
                           spans=[[0, len(probe)], [len(text) - len(probe), len(text)]],
                           reason="Research control · general practice", estimated_seconds=None)
        return issue_exercise(connection, profile, control), control


def submit(client, profile, exercise, prompt, typed, label, *, retry=False):
    attempt_id = str(uuid5(NAMESPACE_URL, label))
    route = f"{API}/{profile}/attempts"
    payload = typed | {"id": attempt_id, "phrase_id": exercise}
    result = json_response(client.post(route, json=payload))
    if retry and json_response(client.post(route, json=payload)) != result:
        raise RuntimeError("An attempt retry returned a different score or Bounce Keys state")
    with database() as connection:
        row, = history(connection, profile, limit=1)
        model = adaptive_model(connection, profile)
    if row["attempt_id"] != attempt_id or row["phrase_id"] != exercise:
        raise RuntimeError("The stored attempt does not match the issued exercise")
    physical = Counter()
    for event in typed["bounce_trace"]["events"]:
        if event["kind"] == "down":
            physical["keydowns"] += 1
            if event.get("repeat"):
                physical["os_repeat_ticks"] += 1
            if event.get("decision") == "bounce":
                physical["bounce_filtered"] += 1
            elif event.get("decision") == "held":
                physical["held_filtered"] += 1
        elif event["kind"] == "edit" and event["key"] == "deleteContentBackward":
            physical["backspaces"] += 1
    return row | {"issued": prompt, "updates": model["updates"] if model else 0,
                  "physical": dict(physical)}, result.get("bounce")


def run_pair(client, motor, rounds, seed, *, avoid="", scenario="typical", browser=None,
             bounce_keys=False, suppress_repeats=False):
    arms = {name: create_profile(client, bounce_keys) for name in ("adaptive", "general")}
    bounce_settings = {
        name: json_response(client.get(f"{API}/{profile}/bounce-keys"))
        for name, profile in arms.items()
    }
    pair = {"profile": motor.id, "cohort": motor.cohort, "adaptive": [], "general": []}
    skip = -1
    for round_number in range(rounds):
        actual = json_response(client.post(f"{API}/{arms['adaptive']}/exercise",
                                           params={"avoid": avoid, "skip": skip}))
        skip = actual["id"]
        prompt = get_prompt(arms["adaptive"], skip)
        control_id, control = general_control(arms["general"], prompt, avoid)
        if round_number == 0 and prompt.get("target"):
            raise RuntimeError("A fresh profile received a targeted exercise before recording evidence")
        paired_seed = seed_for(seed, scenario, motor.id, round_number)
        for name, exercise, issued in (("adaptive", skip, prompt), ("general", control_id, control)):
            typed = simulate_attempt(motor, issued["text"], paired_seed, scenario=scenario, browser=browser,
                                     bounce_settings=bounce_settings[name], suppress_repeats=suppress_repeats)
            if not typed["final"]:
                raise ValueError("This configuration produced an empty attempt that the practice screen would skip")
            row, snapshot = submit(client, arms[name], exercise, issued, typed,
                                   f"adatype:{paired_seed}:{name}",
                                   retry=(round_number == 0 and name == "adaptive"))
            if snapshot is not None:
                bounce_settings[name] = snapshot
            previous = pair[name][-1]["updates"] if pair[name] else 0
            if row["updates"] - previous != int(row.get("adaptive_reward") is not None):
                raise RuntimeError("A model update did not match the persisted reward")
            pair[name].append(row)
    for name, profile in arms.items():
        progress = json_response(client.get(f"{API}/{profile}/progress"))
        if [row["attempt_id"] for row in progress] != [row["attempt_id"] for row in pair[name]]:
            raise RuntimeError("Progress history is missing attempts or counting a retry twice")
    return pair


def run(profiles, rounds, seed, *, avoid="", scenario="typical", bounce_keys=False, suppress_repeats=False,
        progress=None):
    browser_harness = nullcontext()
    if bounce_keys:
        from motor_v2_eval import BrowserBounce
        browser_harness = BrowserBounce()
    pairs = []
    with TemporaryDirectory(prefix="adatype-practice-eval-") as temp:
        # Use the real endpoints with a separate database for each complete run.
        with patch.dict(os.environ, {"ADATYPE_DB": str(Path(temp) / "evaluation.sqlite3")}), \
                TestClient(app) as client, browser_harness as browser:
            for number, motor in enumerate(profiles, 1):
                pair = run_pair(client, motor, rounds, seed, avoid=avoid, scenario=scenario,
                                browser=browser, bounce_keys=bounce_keys, suppress_repeats=suppress_repeats)
                pairs.append(pair)
                if progress is not None:
                    progress(number, motor.cohort)
    result = summarize_pairs(pairs, seed=seed)
    failed = {key: count for key, count in result["pooled"]["consistency_checks"].items() if count}
    if failed:
        raise RuntimeError(f"Practice consistency checks failed: {failed}")
    return result


def source_hashes():
    paths = [
        "backend/main.py", "backend/adaptive_practice.py", "backend/practice_words.py", "backend/store.py",
        "backend/phrases.py", "backend/typing_model.py", "backend/bounce.py", "backend/practice.py",
        "backend/practice-priors.json", "backend/learned_corrector.py", "backend/corrector-priors.json",
        "frontend/src/bounce.ts", "research/motor_v2_sim.py", "research/motor_v2_bounce.mjs",
        "research/live_practice_sim.py", "research/live_practice_metrics.py", "research/evaluate_live_practice.py",
    ]
    return {path: digest(ROOT / path) for path in paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fit", type=Path, default=DEFAULT_FIT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--profiles-per-cohort", type=int, default=DEFAULT_PROFILES)
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS)
    parser.add_argument("--cohort", choices=COHORTS, action="append")
    parser.add_argument("--scenario", choices=SCENARIOS, default="typical")
    parser.add_argument("--avoid", default="")
    parser.add_argument("--bounce-keys", action="store_true")
    parser.add_argument("--suppress-repeats", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    cohorts = tuple(dict.fromkeys(args.cohort or COHORTS))
    if args.profiles_per_cohort < 1 or not 1 <= args.rounds <= 200:
        parser.error("use at least one profile per cohort and 1–200 rounds")
    if len(args.avoid) > 26 or any(not "a" <= char <= "z" for char in args.avoid):
        parser.error("--avoid must contain at most 26 lowercase ASCII letters")
    if not WordPool(args.avoid, ()).allowed:
        parser.error("--avoid excludes every available practice word")
    try:
        provenance = source_metadata(args.fit)
        profiles = [profile for cohort in cohorts
                    for profile in load_profiles(args.profiles_per_cohort, args.seed, args.fit, cohort=cohort)]
    except (OSError, ValueError) as error:
        parser.exit(2, f"Could not load motor-v2 profiles: {error}\n")

    config = {"seed": args.seed, "profiles_per_cohort": args.profiles_per_cohort, "cohorts": cohorts,
              "rounds": args.rounds, "scenario": args.scenario, "avoid": args.avoid,
              "bounce_keys": args.bounce_keys, "suppress_repeats": args.suppress_repeats,
              "bounce_policy": [asdict(value) if is_dataclass(value) else value for value in bounce_config()],
              "learned_corrector_updates": corrector_ready()}
    aggregate = run(profiles, args.rounds, args.seed, avoid=args.avoid, scenario=args.scenario,
                    bounce_keys=args.bounce_keys, suppress_repeats=args.suppress_repeats,
                    progress=lambda n, cohort: print(f"[{n}/{len(profiles)}] {cohort} profile evaluated", flush=True))
    report = {
        "version": 1, "configuration": config, "motor_model": provenance, "vocabulary_sha256": VOCABULARY_SHA256,
        "implementation_sha256": source_hashes(),
        "design": "Stationary simulated profiles; paired attempts share a seed. Control uses general practice "
                  "with the same embedded assessment words when the live policy picks a target.",
        "scope": "The harness exercises the live API, physical trace interpretation, reward, persistence and "
                 "progress. It does not model long-term skill change or clinical outcomes.",
        "results": aggregate,
    }
    fingerprint = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:10]
    out = args.out or OUT / f"{args.scenario}-{fingerprint}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, report)
    print(f"Saved aggregate results to {out}")


if __name__ == "__main__":
    main()
