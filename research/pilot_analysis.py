"""Analyze supervised AdaType pilot CSVs. Reports contain no participant codes."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from math import isfinite
from pathlib import Path
from random import Random
import re
from statistics import mean, quantiles

FIELDS = ("participant", "order", "block", "condition", "prompt_id", "target_chars", "outcome",
          "elapsed_ms", "effective_wpm", "cer", "manual_corrections", "correction_unavailable")
PROMPTS = ((0, 1), (10, 11, 12), (20, 21, 22), (30, 31))
BLOCKS = ("baseline", "first", "second", "transfer")
LENGTHS = (31, 33, 32, 32, 34, 33, 33, 34, 34, 34)
PLAN = dict(zip((item for block in PROMPTS for item in block), LENGTHS))
METRICS = ("effective_wpm", "cer_percent", "manual_per_100_target_chars")


def load(paths):
    sessions = {}
    for path in paths:
        with Path(path).open(newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != list(FIELDS):
                raise ValueError(f"{path.name}: unrecognized pilot score columns")
            rows = list(reader)
        if not rows:
            raise ValueError(f"{path.name}: no recorded attempts")
        code, order = rows[0]["participant"], rows[0]["order"]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{2,23}", code or "") or order not in ("ab", "ba"):
            raise ValueError(f"{path.name}: invalid participant code or condition order")
        if code in sessions:
            raise ValueError(f"{path.name}: duplicate participant export")
        for row, (block, prompt) in zip(rows, [(b, i) for b, ids in zip(BLOCKS, PROMPTS) for i in ids]):
            enabled = (order == "ab" and block == "second") or (order == "ba" and block == "first")
            if (None in row or any(value is None for value in row.values()) or row["participant"] != code or row["order"] != order or row["block"] != block or
                    row["condition"] != ("suggest" if enabled else "off") or int(row["prompt_id"]) != prompt or
                    int(row["target_chars"]) != PLAN[prompt] or row["outcome"] not in ("scored", "skipped", "pasted") or
                    row["correction_unavailable"] not in ("0", "1")):
                raise ValueError(f"{path.name}: unexpected pilot order or trial")
            fields = ("elapsed_ms", "effective_wpm", "cer", "manual_corrections")
            if row["outcome"] == "scored":
                values = [float(row[k]) for k in fields]
                if (any(not isfinite(n) or n < 0 for n in values) or not values[0] or
                        not values[0].is_integer() or not values[3].is_integer()):
                    raise ValueError(f"{path.name}: invalid scores")
            elif any(row[k] != "" for k in fields):
                raise ValueError(f"{path.name}: unscored row contains scores")
        if len(rows) > len(PLAN):
            raise ValueError(f"{path.name}: too many attempts")
        sessions[code] = order, rows
    return sessions


def metrics(rows):
    return (
        mean(float(row["effective_wpm"]) for row in rows),
        100 * mean(float(row["cer"]) for row in rows),
        100 * sum(int(row["manual_corrections"]) for row in rows) / sum(int(row["target_chars"]) for row in rows),
    )


def paired(values):
    if not values:
        return {"participants": 0, "mean_difference": None, "ci95": None}
    interval = None
    if len(values) >= 2:
        rng = Random(78)
        samples = [mean(rng.choices(values, k=len(values))) for _ in range(5000)]
        bounds = quantiles(samples, n=40, method="inclusive")
        interval = [bounds[0], bounds[-1]]
    return {"participants": len(values), "mean_difference": mean(values), "ci95": interval}


def analyze(sessions):
    outcomes, order_counts, components = Counter(), Counter(), defaultdict(list)
    unavailable = 0
    for order, rows in sessions.values():
        order_counts[order] += 1
        outcomes.update(row["outcome"] for row in rows)
        unavailable += sum(row["correction_unavailable"] == "1" for row in rows)
        groups = defaultdict(list)
        for row in rows:
            if row["outcome"] == "scored" and row["correction_unavailable"] == "0":
                groups[row["block"]].append(row)
        if len(groups["first"]) == len(groups["second"]) == 3:
            a, b = [metrics(groups[block]) for block in ("first", "second")]
            on, off = (b, a) if order == "ab" else (a, b)
            delta = [x - y for x, y in zip(on, off)]
            components["suggestions_minus_off"].append(delta)
            components[f"order_{order}_suggestions_minus_off"].append(delta)
        if len(groups["baseline"]) == len(groups["transfer"]) == 2:
            first, last = [metrics(groups[block]) for block in ("baseline", "transfer")]
            components["immediate_transfer_minus_baseline"].append([b - a for a, b in zip(first, last)])
    return {
        "participants": len(sessions), "orders": order_counts, "outcomes": outcomes,
        "attempts_with_unavailable_correction": unavailable,
        "effects": {label: {name: paired([values[i] for values in components[label]])
                            for i, name in enumerate(METRICS)}
                    for label in ("suggestions_minus_off", "order_ab_suggestions_minus_off",
                                  "order_ba_suggestions_minus_off", "immediate_transfer_minus_baseline")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path, help="One CSV per consented participant")
    args = parser.parse_args()
    try:
        print(json.dumps(analyze(load(args.csv)), indent=2, sort_keys=True))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Pilot input error: {exc}\n")


if __name__ == "__main__":
    main()
