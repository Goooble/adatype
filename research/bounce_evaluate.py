"""Replay the motor-first event streams and score later attempts by injected intent."""
import argparse
from collections import Counter
from itertools import groupby
import json

from bounce import calibrate, calibrate_after_attempt, config, new_state, observations, repeat_gaps
from motor_timing import OUTPUT


def initials(trial):
    """Simulator's first-pass strokes, independent of prompt-alignment labels."""
    injected = {position: (kind, wanted, typed) for position, kind, wanted, typed in trial["injected"]}
    target, position, result = trial["target"], 0, []
    while position < len(target):
        glyph = target[position]
        kind, wanted, typed = injected.get(position, (None, glyph, glyph))
        if kind == "bounce":
            result.extend([(typed[0], "intentional"), (typed[1], "accidental")])
        elif kind == "extra":
            result.extend([(typed[0], "intentional"), (typed[1], None)])
        elif kind == "repeat":
            result.append((wanted, "intentional"))
        else:
            label = None if kind == "neighbor" else "intentional"
            result.extend((char, label) for char in typed)
        position += len(wanted)
    return result


def physical_stream(trial):
    expected = iter(initials(trial))
    for stamp, kind, key, repeat, repair in trial["events"]:
        printable = len(key) == 1
        code = "Space" if key == " " else "Key" + key.upper() if key.isascii() and key.isalpha() else key
        label = None
        if kind == "down" and printable and not (repair or repeat):
            wanted, label = next(expected)
            if key != wanted:
                raise ValueError("Injected strokes do not match the simulator event stream")
        yield {"kind": kind, "key": key, "code": code, "eligible": printable, "repeat": repeat,
               "ms": stamp, "at_end": True, "label": label}
    if next(expected, None) is not None:
        raise ValueError("Unmatched simulated strokes")


def replay(events, gaps, threshold):
    shown, trace, counts = "", [], Counter()
    for index, event in enumerate(events):
        if event["kind"] != "down":
            trace.append(event)
            continue
        key, code = event["key"], event["code"]
        gap = gaps.get(index)
        filtered = gap is not None and gap < threshold(code)
        trace.append(event | {"decision": "bounce" if filtered else "accepted"})
        if gap is not None and event["label"]:
            counts[(event["label"], "filtered" if filtered else "accepted")] += 1
        if filtered:
            continue
        if event["eligible"]:
            start, removed, inserted, edit = len(shown), "", key, "insertText"
        elif key == "Backspace" and shown:
            start, removed, inserted, edit = len(shown)-1, shown[-1], "", "deleteContentBackward"
        else:
            continue
        shown = shown[:start] + inserted
        trace.append({"kind": "edit", "ms": event["ms"], "key": edit,
                      "edit": {"start": start, "removed": removed, "inserted": inserted, "after": shown}})
    return trace, counts


def report(counts, penalty):
    hits = counts[("accidental", "filtered")]
    missed = counts[("accidental", "accepted")]
    blocked = counts[("intentional", "filtered")]
    intentional = counts[("intentional", "accepted")] + blocked
    return {
        "accidental_samples": hits + missed, "intentional_samples": intentional,
        "accidental_suppressed": hits, "accidental_missed": missed, "intentional_suppressed": blocked,
        "accidental_suppression_rate": round(hits / (hits + missed), 6) if hits + missed else None,
        "intentional_suppression_rate": round(blocked / intentional, 6) if intentional else None,
        "weighted_loss": missed + penalty * blocked,
    }


def evaluate(path, sensitivity_ms, holdout, *, calibration=calibrate):
    settings = config()
    default_ms, _, penalty, *_ = settings
    totals = {name: Counter() for name in ("disabled", "default", "personal_global", "per_key", "static_sensitivity")}
    population = Counter()
    with path.open() as dataset:
        for _, trials in groupby(map(json.loads, dataset), key=lambda row: row["profile"]):
            trials = list(trials)
            if len(trials) <= holdout:
                raise ValueError("Every profile needs calibration and holdout attempts")
            state = new_state()
            attempts = []
            population["profiles"] += 1
            for index, trial in enumerate(trials):
                events = list(physical_stream(trial))
                repeats = list(repeat_gaps(events))
                gaps = {position: gap for position, _, gap in repeats}
                global_ms = default_ms if state["personal_ms"] is None else state["personal_ms"]

                def personal_key(code):
                    return state["keys"].get(code, global_ms)

                if index < len(trials) - holdout:
                    trace, _ = replay(events, gaps, personal_key)
                    labels = observations(trial["target"], trace)
                    population["calibration_attempts"] += 1
                    population.update("label_" + row["label"] for row in labels)
                    attempts.append((index + 1, labels))
                    calibration(state, attempts, settings)
                    continue
                population["holdout_attempts"] += 1
                population["holdout_attempts_with_bursts"] += any(prior in gaps for _, prior, _ in repeats)
                for name, resolver in (
                    ("disabled", lambda _: 0), ("default", lambda _: default_ms),
                    ("personal_global", lambda _: global_ms), ("per_key", personal_key),
                    ("static_sensitivity", lambda _: sensitivity_ms),
                ):
                    _, counts = replay(events, gaps, resolver)
                    totals[name].update(counts)
            coverage = "profiles_with_validation" if calibration is calibrate else "profiles_with_model_fit"
            population[coverage] += bool(state["checks"])
            population["profiles_with_personal_global"] += state["personal_ms"] is not None
            population["profiles_with_per_key"] += bool(state["keys"])
    return {"coverage": population, "default_ms": default_ms, "static_sensitivity_ms": sensitivity_ms,
            "conditions": {name: report(counts, penalty) for name, counts in totals.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--static-ms", type=int, default=50)
    parser.add_argument("--holdout-attempts", type=int, default=4)
    parser.add_argument("--calibration", choices=("historical", "logistic"), default="historical")
    args = parser.parse_args()
    if not 0 <= args.static_ms <= 1000 or args.holdout_attempts < 1:
        parser.error("Static delay must be 0–1000 ms and holdout size must be positive")
    calibration = calibrate if args.calibration == "historical" else calibrate_after_attempt
    output = evaluate(OUTPUT / (args.split + ".jsonl"), args.static_ms, args.holdout_attempts,
                      calibration=calibration)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
