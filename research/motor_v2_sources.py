"""Bounded adapters for external comparisons. No external data enters the fit."""
import csv
from hashlib import sha256
import io
import json
from zipfile import ZipFile


def json_rows(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def aalto_records(audit_path, imports_path, metadata_path):
    """Use the fixed, verified repo test sample and the actual layout/device metadata."""
    with metadata_path.open(encoding="utf-8", errors="replace", newline="") as stream:
        people = {
            sha256(row["PARTICIPANT_ID"].encode()).hexdigest()[:24]
            for row in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
            if row.get("LAYOUT", "").lower() == "qwerty"
            and row.get("KEYBOARD_TYPE", "").lower() in {"full", "laptop"}
        }
    imports = {
        (row["participant"], row["trial"]): row for row in json_rows(imports_path)
        if row["split"] == "test" and row["participant"] in people
    }
    for trace in json_rows(audit_path):
        ident = trace["participant"], trace["trial"]
        if ident not in imports or trace["surviving_events"] is None:
            continue
        trial = imports[ident]
        strokes = [
            ["Backspace" if key in {"BKSP", "BACKSPACE", "\x08"} else key, down, up]
            for key, down, up in trace["events"]
            if key in {"BKSP", "BACKSPACE"} or len(key) == 1
        ]
        yield {"person": ident[0], "attempt": ident[1], "target": trial["target"],
               "typed": trial["typed"], "strokes": strokes, "status": "verified"}


def neuro_records(path):
    """Timing only. Keep visits of each clinical participant under one identifier."""
    with ZipFile(path) as archive:
        visits = {}
        for name in archive.namelist():
            if "/GT_DataPD_" not in name:
                continue
            cohort = name.split("/")[0]
            with archive.open(name) as stream:
                for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig")):
                    person = sha256(f"{cohort}:{row['pID']}".encode()).hexdigest()[:24]
                    for field in ("file_1", "file_2"):
                        if row.get(field):
                            visits[cohort, row[field].strip()] = person, row["gt"].lower() == "true"
        for name in archive.namelist():
            components = name.split("/")
            if len(components) < 3 or not components[1].startswith("data_"):
                continue
            ident = visits.get((components[0], components[-1]))
            if ident is None:
                continue
            strokes = []
            with archive.open(name) as stream:
                for key, hold, release, press in csv.reader(io.TextIOWrapper(stream, encoding="utf-8")):
                    duration, down, up = float(hold), float(press), float(release)
                    if down >= 0 and 0 < duration <= 5 and abs(up - down - duration) <= .002:
                        if len(key) == 1 or key == "space":
                            strokes.append([" " if key == "space" else key, 1000 * down, 1000 * up])
            yield {"person": ident[0], "cohort": "parkinsons" if ident[1] else "control",
                   "status": "timing_only", "strokes": sorted(strokes, key=lambda stroke: stroke[1])}


def mendeley_reference(path):
    """Summarize frozen donor-bank timing on the held-out source participant hashes."""
    from motor_timing import split_for

    bank = json.loads(path.read_text())["gaps"]["2000"]
    for person, blocks in bank.items():
        if split_for(person) == "test":
            yield {"person": person, "cohort": "parkinsons", "status": "timing_only",
                   "timing_blocks": blocks}
