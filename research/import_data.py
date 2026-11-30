"""Stream real typing samples and summarize timing archives without extracting them."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
from itertools import groupby
import json
from math import isfinite
from pathlib import Path
from random import Random
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "data"
AALTO = ("PARTICIPANT_ID", "TEST_SECTION_ID", "SENTENCE", "USER_INPUT",
         "KEYSTROKE_ID", "PRESS_TIME", "RELEASE_TIME", "LETTER", "KEYCODE")
TIMING_COLUMNS = {
    "neuroqwerty": ("key", "hold_s", "release_s", "press_s"),
    "tappy": ("participant", "date", "timestamp", "hand", "hold_ms", "transition", "latency_ms", "flight_ms"),
}
SAMPLE_SEED = 42


def normalize(phrase):
    return " ".join(phrase.lower().split())


def partition(value):
    bucket = sha256(value.encode()).digest()[0]
    return "train" if bucket < 180 else "validation" if bucket < 218 else "test"


def aalto_records(path, limit, reserved, output):
    names = subprocess.check_output(["unzip", "-Z1", path], text=True).splitlines()
    names = sorted(name for name in names if name.endswith("_keystrokes.txt"))
    sampled = sorted(Random(SAMPLE_SEED).sample(names, min(limit, len(names))))
    counts = Counter()
    participants, prompts = defaultdict(set), defaultdict(set)
    verified = Counter()
    with output.open("w") as destination:
        for offset in range(0, len(sampled), 100):
            command = ["unzip", "-p", path, *sampled[offset:offset + 100]]
            with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
                stream = io.TextIOWrapper(process.stdout, encoding="utf-8", errors="replace")
                rows = csv.reader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
                def valid_rows():
                    for row in rows:
                        if tuple(row) == AALTO:
                            continue
                        counts["rows"] += 1
                        if len(row) == len(AALTO) and row[0].isdigit() and row[1].isdigit():
                            yield row
                        else:
                            counts["malformed_rows"] += 1
                for (user, section), trial in groupby(valid_rows(), key=lambda row: (row[0], row[1])):
                    records = list(trial)
                    counts["trials"] += 1
                    target, typed = records[0][2:4]
                    if any(row[2:4] != [target, typed] for row in records):
                        counts["inconsistent_trials"] += 1
                        continue
                    target, typed = normalize(target), normalize(typed)
                    split = partition("user:" + user)
                    exclusion = ("empty_text" if not target or not typed else
                                 "reserved_phrase" if target in reserved else
                                 "partition_conflict" if split != partition("phrase:" + target) else None)
                    if exclusion:
                        counts["excluded_trials"] += 1
                        counts[exclusion] += 1
                        continue
                    timings = []
                    replay = []
                    supported_replay = True
                    first = last = None
                    backspaces = 0
                    for row in records:
                        try:
                            press, release = int(row[5]), int(row[6])
                        except ValueError:
                            counts["invalid_timings"] += 1
                            supported_replay = False
                            continue
                        key = row[7]
                        if len(key) == 1 or key == "SPACE":
                            replay.append(" " if key == "SPACE" else key)
                        elif key in {"BACKSPACE", "BKSP"}:
                            backspaces += 1
                            if replay:
                                replay.pop()
                        elif key not in {"SHIFT", "CAPS LOCK", "CAPSLOCK", "ENTER"}:
                            supported_replay = False
                            counts["unsupported_key_events"] += 1
                        letter = " " if key == "SPACE" else key.lower()
                        if len(letter) == 1 and letter.isascii():
                            timings.append([letter, press, release])
                        first = press if first is None else min(first, press)
                        last = release if last is None else max(last, release)
                    replay_matches = supported_replay and normalize("".join(replay)) == typed
                    counts["replay_matches" if replay_matches else "replay_unverified"] += 1
                    counts[split] += 1
                    participants[split].add(user)
                    prompts[split].add(target)
                    if replay_matches:
                        verified[split] += 1
                    destination.write(json.dumps({
                        "participant": sha256(user.encode()).hexdigest()[:24],
                        "trial": int(section), "split": split, "target": target, "typed": typed,
                        "replay_verified": replay_matches, "events": timings,
                        "started_ms": first, "manual_corrections": backspaces,
                        "elapsed_ms": max(1, last - first) if first is not None else None,
                    }) + "\n")
            if process.returncode:
                raise RuntimeError(f"Unzip failed for Aalto sample batch {offset}")
    splits = ("train", "validation", "test")
    for groups in (participants, prompts):
        if any(groups[a] & groups[b] for i, a in enumerate(splits) for b in splits[i + 1:]):
            raise ValueError("Aalto data leaked across partitions")
    return {"columns": AALTO, "available_participant_files": len(names),
            "sampled_participant_files": len(sampled), "sample_seed": SAMPLE_SEED,
            "reserved_phrase_count": len(reserved), "counts": dict(counts),
            "splits": {name: {"participants": len(participants[name]), "prompts": len(prompts[name]),
                              "trials": counts[name], "replay_verified": verified[name]} for name in splits}}


def summarize_timing(path, source):
    counts = Counter()
    participant_ids = set()
    fields = {"hold_ms": Counter(), "latency_ms": Counter(), "flight_ms": Counter()}
    def add(field, value, low, high):
        if isfinite(value) and low <= value <= high:
            fields[field][round(value)] += 1
        else:
            counts[f"discarded_{field}"] += 1

    with ZipFile(path) as archive:
        visits = {}
        if source == "neuroqwerty":
            for metadata in (item for item in archive.namelist() if "/GT_Data" in item):
                cohort = metadata.split("/")[0]
                with archive.open(metadata) as file:
                    for row in csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig")):
                        for column, name in row.items():
                            if column.startswith("file_") and name:
                                visits[cohort, name.strip()] = (cohort, row["pID"])
        for member in archive.namelist():
            name = Path(member).name
            is_neuro = source == "neuroqwerty"
            if is_neuro:
                if not (name.endswith(".csv") and "/data_" in member and not name.startswith(".")):
                    continue
                identity = visits.get((member.split("/")[0], name))
                if identity is None:
                    counts["unmatched_visit_files"] += 1
                    continue
                participant_ids.add(identity)
            elif not (name.endswith(".txt") and "_" in name and not name.startswith(".")):
                continue
            else:
                participant_ids.add(name.split("_")[0])
            counts["files"] += 1
            previous_press = previous_release = None
            with archive.open(member) as stream:
                for line in io.TextIOWrapper(stream, encoding="utf-8", errors="replace"):
                    counts["rows"] += 1
                    columns = line.strip("\r\n").split("," if is_neuro or "\t" not in line else "\t")
                    try:
                        if is_neuro:
                            hold, release, press = [float(value) * 1000 for value in columns[1:4]]
                            add("hold_ms", hold, 0, 5000)
                            if previous_press is not None:
                                add("latency_ms", press - previous_press, 0, 5000)
                                add("flight_ms", press - previous_release, -5000, 5000)
                            previous_press, previous_release = press, release
                        else:
                            hold, latency, flight = float(columns[4]), float(columns[6]), float(columns[7])
                            add("hold_ms", hold, 0, 5000)
                            add("latency_ms", latency, 0, 5000)
                            add("flight_ms", flight, -5000, 5000)
                            counts[f"transition_{columns[5]}"] += 1
                    except (ValueError, IndexError):
                        counts["malformed_rows"] += 1

    def quantiles(histogram):
        total = sum(histogram.values())
        if not total:
            return {}
        targets = [max(1, round(total * level)) for level in (.1, .5, .9)]
        values, cumulative = [], 0
        for value, weight in sorted(histogram.items()):
            cumulative += weight
            while len(values) < len(targets) and cumulative >= targets[len(values)]:
                values.append(value)
        return dict(zip(("p10", "median", "p90"), values)) | {"count": total}

    return {"columns": TIMING_COLUMNS["neuroqwerty" if source == "neuroqwerty" else "tappy"],
            "counts": dict(counts), "participant_ids_observed": len(participant_ids),
            "distributions": {key: quantiles(value) for key, value in fields.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aalto-participants", type=int, default=1600)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--timing-only", action="store_true")
    mode.add_argument("--aalto-only", action="store_true")
    args = parser.parse_args()
    if args.aalto_participants < 1:
        parser.error("--aalto-participants must be positive")
    raw, processed = ROOT / "raw", ROOT / "processed"
    processed.mkdir(exist_ok=True)
    report = {}
    if not args.timing_only:
        for required in ("aalto.zip", "phrases2.txt"):
            if not (raw / required).is_file():
                parser.error(f"Missing {required}. Run research/acquire.py to fetch the pinned sources.")
        york = raw / "phrases2.txt"
        reserved = {normalize(line) for line in york.read_text(encoding="utf-8-sig").splitlines() if line.strip()}
        if len(reserved) != 500:
            parser.error("York holdout must contain 500 distinct normalized phrases")
        staging = processed / "aalto.tmp"
        report["aalto"] = aalto_records(raw / "aalto.zip", args.aalto_participants, reserved, staging)
        staging.replace(processed / "aalto.jsonl")
        print("Aalto", report["aalto"]["counts"], flush=True)
    if not args.aalto_only:
        for source, path in {
            "tappy": raw / "tappy" / "Archived-Data.zip",
            "neuroqwerty": raw / "nqmitcsxpd" / "neuroQWERTY.zip",
            "mendeley": raw / "mendeley" / "timing.zip",
        }.items():
            if path.exists():
                report[source] = summarize_timing(path, source)
                print(source, report[source]["counts"], flush=True)
    name = "aalto-audit" if args.aalto_only else "timing-audit" if args.timing_only else "data-audit"
    (processed / f"{name}.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
