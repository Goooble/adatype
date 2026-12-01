"""Recover original Aalto event streams and audit the Week 4 replay filter."""
from collections import Counter
import csv
from hashlib import sha256
from itertools import groupby
import json
from random import Random
import subprocess

from import_data import AALTO, ROOT, SAMPLE_SEED, normalize
from train_difficulty import read_jsonl

CONTROL = {"SHIFT", "CAPS LOCK", "CAPSLOCK", "CAPS_LOCK", "ENTER", "CTRL", "ALT", "META"}
BACKSPACE = {"BKSP", "BACKSPACE"}


def replay(events):
    stack, removed = [], []
    for key, press, release in events:
        if key in BACKSPACE:
            if stack:
                removed.append((len(stack) - 1, stack.pop()[0]))
        elif key == "SPACE" or len(key) == 1:
            stack.append((" " if key == "SPACE" else key, press, release))
        elif key not in CONTROL:
            return None, removed
    return stack, removed


def extract(original, archive):
    names = subprocess.check_output(["unzip", "-Z1", archive], text=True).splitlines()
    names = sorted(name for name in names if name.endswith("_keystrokes.txt"))
    names = sorted(Random(SAMPLE_SEED).sample(names, 1600))
    expected_header = tuple(AALTO)
    for offset in range(0, len(names), 100):
        command = ["unzip", "-p", archive, *names[offset:offset + 100]]
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True,
                              encoding="utf-8", errors="replace") as process:
            rows = (row for row in csv.reader(process.stdout, delimiter="\t", quoting=csv.QUOTE_NONE)
                    if len(row) == len(AALTO) and tuple(row) != expected_header
                    and row[0].isdigit() and row[1].isdigit())
            for (user, section), group in groupby(rows, key=lambda row: (row[0], row[1])):
                uid = sha256(user.encode()).hexdigest()[:24]
                lookup = (uid, int(section))
                if lookup not in original:
                    continue
                source = list(group)
                prompt, final = source[0][2:4]
                stored = original[lookup]
                if (any(row[2:4] != [prompt, final] for row in source)
                    or (normalize(prompt), normalize(final)) != (stored["target"], stored["typed"])):
                    raise ValueError("Imported Aalto trial does not match its raw prompt and final text")
                events = []
                for row in source:
                    try:
                        press, release = int(row[5]), int(row[6])
                    except ValueError:
                        continue
                    events.append((row[7], press, release))
                yield stored, events
        if process.returncode:
            raise RuntimeError(f"Could not read Aalto archive batch {offset}")


def main():
    directory = ROOT / "processed"
    rows = read_jsonl(directory / "aalto.jsonl")
    lookup = {(row["participant"], row["trial"]): row for row in rows}
    if len(lookup) != len(rows):
        raise ValueError("Imported trial identities are not unique")
    output = directory / "verification"
    output.mkdir(exist_ok=True)
    counts, controls = Counter(), Counter()
    with (output / "aalto_event_audit.jsonl.tmp").open("w") as file:
        for row, events in extract(lookup, ROOT / "raw" / "aalto.zip"):
            controls.update(key for key, _, _ in events
                            if len(key) != 1 and key not in CONTROL | BACKSPACE | {"SPACE"})
            surviving, removed = replay(events)
            matches = surviving is not None and normalize("".join(key for key, *_ in surviving)) == row["typed"]
            counts["raw_trial_pairs_verified"] += 1
            counts["simple_replay_verified"] += matches
            counts["recovered_from_original_filter"] += matches and not row["replay_verified"]
            counts["discarded_from_original_filter"] += not matches and row["replay_verified"]
            counts["verified_trials_with_backspace"] += matches and bool(removed)
            counts["verified_exact_final_with_backspace"] += matches and bool(removed) and row["target"] == row["typed"]
            counts["removed_printable_events_in_verified_trials"] += len(removed) if matches else 0
            file.write(json.dumps({"participant": row["participant"], "trial": row["trial"],
                                   "events": events, "removed": removed if matches else [],
                                   "surviving_events": surviving if matches else None}) + "\n")
    if counts["raw_trial_pairs_verified"] != len(lookup):
        raise ValueError("Failed to locate all imported trial identities")
    (output / "aalto_event_audit.jsonl.tmp").replace(output / "aalto_event_audit.jsonl")
    result = dict(counts) | {"unsupported_event_tokens": dict(controls.most_common(30))}
    (output / "raw_audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
