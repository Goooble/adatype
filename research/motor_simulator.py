"""Motor-first scenario simulator. Timing is empirical; error and repair rules are assumptions."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from random import Random
from statistics import median

from motor_timing import OUTPUT, split_for
from phrases import PHRASES
from typing_model import NEAR, POSITIONS

FAMILIES = ("slow", "inconsistent", "repeat-prone", "reach-limited", "modifier difficulty", "mixed")
GRID = (0, .005, .02, .05, .10)
COUNTS = {"train": 700, "validation": 150, "test": 150}
TRIALS = 16
CALIBRATION = 4
REPEAT_DELAY = 350
REPEAT_PERIOD = 65
PROMPTS = {
    "train": (
        *PHRASES[:8], "Mira wrote a Little note", "Ava filled the Green bag",
        "Ben will bring a Blue bowl", "Zara found the old Brass key",
        "Emma set the Tall jar down", "Cal hung a Bright lamp up",
        "Milo had a Quick cold swim", "Nina folded the Soft cloth",
    ),
    "validation": (
        *PHRASES[8:16], "Nora borrowed a Red book", "Liam called the Town hall",
        "Jules saw a Yellow wall", "Omar fell near the West gate",
        "Iris packed the Glass cups", "Eli chose a Long green stem",
        "Sana rang the Brass dinner bell", "Theo filled the Red kettle",
    ),
    "test": (
        *PHRASES[16:], "Tara left a Tall glass", "Ravi saw the Queen arrive",
        "Leo pulled the Bell rope", "Anya carried a Small quilt",
        "Sofia found the Black boat", "Dev picked the Fresh plums",
        "Nell shut the Green door", "Arjun lifted a Wooden crate",
    ),
}
MECHANISMS = {
    "repeat-prone": ("repeat", "bounce"),
    "reach-limited": ("omit", "neighbor", "extra"),
    "modifier difficulty": ("modifier",),
    "mixed": ("repeat", "bounce", "omit", "neighbor", "extra", "modifier", "swap"),
}


def donor_groups(bank):
    groups = defaultdict(list)
    for person, blocks in bank.items():
        if split_for(person) == "train":
            groups[split_for("synthetic:" + person)].append((person, blocks))
    return groups


def select_donor(rng, choices, family):
    # Filter by behavioral timing summaries without changing the donor’s measured blocks.
    def center(person):
        return median(gap for block in person[1] for _, gap in block)

    def spread(person):
        values = sorted(gap for block in person[1] for _, gap in block)
        return values[len(values) * 9 // 10] - values[len(values) // 10]

    if family == "slow":
        choices = sorted(choices, key=center)[len(choices) // 2:]
    if family == "inconsistent":
        choices = sorted(choices, key=spread)[len(choices) // 2:]
    return rng.choice(choices)


def simulate(prompt, blocks, family, rate, rng, repair_probability):
    events, words, injected, physical = [], [], [], []
    offset, clock, repair_ms, opportunities = 0, 0.0, 0.0, 0
    block = iter(rng.choice(blocks))
    last_release = {}

    def timing():
        nonlocal block
        event = next(block, None)
        if event is None:
            block = iter(rng.choice(blocks))
            event = next(block)
        return event

    def keypress(key, hold, gap, repair=False, repeat=False):
        nonlocal clock
        clock = max(clock + gap, last_release.get(key.lower(), 0) + 1)
        if key.isupper():
            events.append([round(max(0, clock - 1), 2), "down", "Shift", False, repair])
        events.append([round(clock, 2), "down", key, False, repair])
        release = clock + hold
        last_release[key.lower()] = release
        n = 0
        if repeat:
            tick = clock + REPEAT_DELAY
            while tick < release:
                events.append([round(tick, 2), "down", key, True, repair])
                n += 1
                tick += REPEAT_PERIOD
        events.append([round(release, 2), "up", key, False, repair])
        if key.isupper():
            events.append([round(clock + .05, 2), "up", "Shift", False, repair])
        if not repair:
            physical.append((clock, hold))
        if repeat:
            # This scenario models an unintended hold ending before the next deliberate action.
            # Keep repeat events ahead of the next intended character in chronological replay.
            clock = release
        return key * (n + 1)

    for index, word in enumerate(prompt.split()):
        initial, filtered = "", ""
        j = 0
        while j < len(word):
            wanted = word[j]
            hold, gap = timing()
            kinds = [kind for kind in MECHANISMS.get(family, ())
                     if (kind != "modifier" or wanted.isupper()) and
                     (kind != "swap" or (j + 1 < len(word) and word[j + 1].islower() and
                                         wanted.islower() and word[j + 1] != wanted)) and
                     (kind not in {"extra", "neighbor"} or wanted.islower())]
            if rate == .10:
                # High-intensity stress uses one enabled mechanism within a profile family.
                primary = MECHANISMS.get(family, (None,))[0]
                kinds = [kind for kind in kinds if kind == primary]
            opportunities += bool(kinds)
            kind = rng.choice(kinds) if kinds and rng.random() < rate else None
            actual = wanted
            if kind == "omit":
                actual = ""
            elif kind == "neighbor":
                actual = rng.choice(NEAR[wanted])
            elif kind == "extra":
                actual += rng.choice(NEAR[wanted])
            elif kind == "modifier":
                actual = wanted.lower()
            elif kind == "swap":
                wanted += word[j + 1]
                actual = wanted[::-1]
            elif kind == "bounce":
                actual *= 2
            start = j
            if not actual:
                clock += gap
            before_repeat = actual
            if kind == "repeat":
                hold = max(hold, REPEAT_DELAY + REPEAT_PERIOD * rng.randint(1, 4))
            typed = ""
            for k, key in enumerate(actual):
                h, delay = (hold, gap) if k == 0 else timing()
                if kind == "bounce" and k == 0:
                    h = min(h, 45)
                if kind == "bounce" and k == 1:
                    delay = h = 50
                typed += keypress(key, h, delay, repeat=kind == "repeat")
            if kind:
                injected.append((offset + start, kind, wanted, typed))
            initial += typed
            filtered += before_repeat
            j += len(wanted)

        final, actions, cost = initial, 0, 0.0
        if initial != word and rng.random() < repair_probability:
            prefix = 0
            while prefix < min(len(word), len(initial)) and word[prefix] == initial[prefix]:
                prefix += 1
            start = clock
            deletes = len(initial) - prefix
            for key in ["Backspace"] * deletes + list(word[prefix:]):
                keypress(key, *timing(), repair=True)
            cost = clock - start
            actions = deletes + len(word) - prefix
            repair_ms += cost
            final = word
        words.append({"target": word, "initial": initial, "filtered": filtered, "final": final,
                      "repair_actions": actions, "repair_ms": round(cost, 2)})
        if index < len(prompt.split()) - 1:
            keypress(" ", *timing())
        offset += len(word) + 1
    order = {"up": 0, "down": 1}
    events.sort(key=lambda event: (event[0], order[event[1]]))
    return {"target": prompt, "words": words, "events": events, "injected": injected,
            "physical": physical, "elapsed_ms": round(max(event[0] for event in events), 2) if events else clock,
            "repair_ms": round(repair_ms, 2), "error_opportunities": opportunities}


def main():
    bank = json.loads((OUTPUT / "mendeley.json").read_text())["gaps"]["2000"]
    groups = donor_groups(bank)
    assert all(groups[split] and len(PROMPTS[split]) >= TRIALS for split in COUNTS)
    assert all(not set(PROMPTS[a]) & set(PROMPTS[b]) for i, a in enumerate(COUNTS) for b in list(COUNTS)[i + 1:])
    rng = Random(702)
    manifest = {"seed": 702, "profiles": sum(COUNTS.values()), "trials_per_profile": TRIALS,
                "calibration_trials": CALIBRATION, "error_grid_assumed": GRID,
                "repeat_delay_and_period_assumed_ms": [REPEAT_DELAY, REPEAT_PERIOD],
                "empirical_bank_sha256": sha256((OUTPUT / "mendeley.json").read_bytes()).hexdigest(),
                "splits": {}}
    start = 0
    for split, count in COUNTS.items():
        path = OUTPUT / f"{split}.jsonl"
        digest, mechanisms, families = sha256(), Counter(), Counter()
        temp = path.with_suffix(".tmp")
        with temp.open("wb") as output:
            for ordinal in range(count):
                profile = start + ordinal
                family = FAMILIES[ordinal % len(FAMILIES)]
                rate = GRID[(ordinal // len(FAMILIES)) % (len(GRID) if split == "test" else len(GRID) - 1)]
                repair = (0, .5, .9)[(ordinal // (len(FAMILIES) * len(GRID))) % 3]
                donor, blocks = select_donor(rng, groups[split], family)
                families[family] += 1
                for i in range(TRIALS):
                    prompt = PROMPTS[split][(i + profile) % len(PROMPTS[split])]
                    trial = simulate(prompt, blocks, family, rate, rng, repair)
                    mechanisms.update(k for _, k, *_ in trial["injected"])
                    row = {"profile": profile, "family": family, "rate": rate, "repair_probability": repair,
                           "trial": i, "donor": donor, **trial}
                    line = (json.dumps(row, separators=(",", ":")) + "\n").encode()
                    output.write(line)
                    digest.update(line)
        temp.replace(path)
        manifest["splits"][split] = {"profiles": count, "trials": count * TRIALS,
                                      "sha256": digest.hexdigest(), "families": families, "mechanisms": mechanisms}
        start += count
        print(split, count * TRIALS, dict(mechanisms), flush=True)
    (OUTPUT / "simulation-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
