"""Build bounded participant-balanced timing block banks from pinned archives."""
from collections import defaultdict
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
from random import Random
import re
from zipfile import ZipFile

from import_data import ROOT

OUTPUT = ROOT / "processed" / "motor_first"
GAPS = (1000, 2000, 5000)
BLOCK = 32
RESERVOIR = 32
MINIMUM = 8


def split_for(person):
    bucket = sha256(person.encode()).digest()[0]
    return "train" if bucket < 180 else "validation" if bucket < 218 else "test"


def add_blocks(windows, buffers, seen, rng, person, limit):
    if len(buffers[limit]) < MINIMUM:
        buffers[limit].clear()
        return
    group = windows[str(limit)][person]
    seen[limit, person] += 1
    n = seen[limit, person]
    if len(group) < RESERVOIR:
        group.append(buffers[limit][:])
    elif (slot := rng.randrange(n)) < RESERVOIR:
        group[slot] = buffers[limit][:]
    buffers[limit].clear()


def collect(files, source, eligible, parse):
    windows = {str(gap): defaultdict(list) for gap in GAPS}
    seen, rng = defaultdict(int), Random(42)
    for name, stream in files:
        person = eligible(name)
        if person is None:
            continue
        buffers = {gap: [] for gap in GAPS}
        previous = None
        for line in stream:
            current = parse(line)
            if previous and current and current[0] == previous[0]:
                wall_gap = current[1] - previous[1]
                gap = current[3] if current[3] is not None else wall_gap
                hold = current[2]
                if 0 < gap <= GAPS[-1] and 0 < wall_gap <= GAPS[-1] and 0 < hold <= 5000:
                    event = (round(hold, 2), round(gap, 2))
                    for limit in GAPS:
                        if max(gap, wall_gap) > limit:
                            add_blocks(windows, buffers, seen, rng, person, limit)
                        else:
                            buffers[limit].append(event)
                            if len(buffers[limit]) == BLOCK:
                                add_blocks(windows, buffers, seen, rng, person, limit)
                    previous = current
                    continue
            for limit in GAPS:
                add_blocks(windows, buffers, seen, rng, person, limit)
            previous = current
        for limit in GAPS:
            add_blocks(windows, buffers, seen, rng, person, limit)
    return {"source": source, "block_max": BLOCK, "block_min": MINIMUM,
            "reservoir_per_person": RESERVOIR, "gaps": windows}


def archive_lines(archive):
    for name in archive.namelist():
        if name.endswith((".txt", ".csv")):
            with archive.open(name) as raw:
                yield name, io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace")


def parse_tappy(line):
    cols = line.rstrip("\r\n").split("\t" if "\t" in line else ",")
    if len(cols) < 8:
        return None
    try:
        clock = cols[2]
        stamp = 1000 * (int(clock[:2]) * 3600 + int(clock[3:5]) * 60 + float(clock[6:]))
        return cols[1], stamp, float(cols[4]), float(cols[6])
    except ValueError:
        return None


def parse_neuro(line):
    cols = line.rstrip().split(",")
    if len(cols) != 4 or not re.fullmatch(r"[a-zA-Z0-9]|space", cols[0].strip('"'), re.I):
        return None
    try:
        press, release = float(cols[3]) * 1000, float(cols[2]) * 1000
        return "", press, release - press, None
    except ValueError:
        return None


def mendeley():
    people = set()
    with ZipFile(ROOT / "raw/mendeley/Archived Users.zip") as metadata:
        for name, stream in archive_lines(metadata):
            if Path(name).name.startswith("User_") and any(
                re.fullmatch(r"\s*Parkinson(?:s|'s)?(?: Disease)?\s*:?\s*true\s*", line, re.I)
                for line in stream
            ):
                people.add(Path(name).stem.removeprefix("User_"))
    with ZipFile(ROOT / "raw/mendeley/timing.zip") as archive:
        def eligible(name):
            person = Path(name).name.split("_")[0]
            return sha256(("mendeley:" + person).encode()).hexdigest()[:20] if person in people else None

        return collect(archive_lines(archive), "Mendeley v3, positive Parkinson flag", eligible, parse_tappy)


def neuro():
    with ZipFile(ROOT / "raw/nqmitcsxpd/neuroQWERTY.zip") as archive:
        visits = {}
        for name in archive.namelist():
            if "/GT_Data" not in name:
                continue
            cohort = name.split("/")[0]
            with archive.open(name) as raw:
                for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                    if row["gt"].lower() == "true":
                        person = sha256(f"neuro:{cohort}:{row['pID']}".encode()).hexdigest()[:20]
                        for key, value in row.items():
                            if key.startswith("file_") and value:
                                visits[cohort, value.strip()] = person
        return collect(archive_lines(archive), "neuroQWERTY, positive Parkinson flag",
                       lambda name: visits.get((name.split("/")[0], Path(name).name)), parse_neuro)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for label, bank in (("mendeley", mendeley), ("neuroqwerty", neuro)):
        temp = OUTPUT / f"{label}.tmp"
        result = bank()
        temp.write_text(json.dumps(result, separators=(",", ":")) + "\n")
        temp.replace(OUTPUT / f"{label}.json")
        print(label, {gap: len(people) for gap, people in result["gaps"].items()}, flush=True)


if __name__ == "__main__":
    main()
