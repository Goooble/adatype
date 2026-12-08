"""Seeded synthetic input streams with separate proposed and actual edit labels."""
from dataclasses import dataclass
from random import Random

from typing_model import NEAR, align


@dataclass(frozen=True)
class Profile:
    id: int
    difficult: str
    severity: float
    latency: float
    hold: float
    pattern: str


PATTERNS = ("omit", "substitute", "insert", "repeat", "hold", "modifier", "transpose", "mixed")


def profiles(seed, count, offset=0, hold=90, latency=185, stress=False):
    rng = Random(seed)
    return [Profile(offset + index, "".join(rng.sample("abcdefghijklmnopqrstuvwxyz", 5)),
                    rng.uniform(.22, .34) if stress else rng.uniform(.08, .22),
                    rng.uniform(.65, 1.45) * latency, rng.uniform(.7, 1.35) * hold,
                    PATTERNS[index % len(PATTERNS)])
            for index in range(count)]


def simulate(target, profile, seed, alternative=False):
    rng = Random(seed)
    index, clock = 0, 0.0
    events, observations, output, injected = [], [], [], []
    previous = ""
    while index < len(target):
        key = target[index]
        expected = emitted = key
        difficult = key in profile.difficult
        chance = profile.severity * (1.7 if difficult else .35)
        if alternative and observations and observations[-1]["error"]:
            chance *= 2.25
        pattern = profile.pattern
        if pattern == "mixed":
            pattern = rng.choice(PATTERNS[:-1])
        label = "none"
        hold = max(24, rng.gauss(profile.hold, 17))
        if key.isalpha() and rng.random() < chance:
            if pattern == "omit":
                emitted, label = "", pattern
            elif pattern == "substitute" and NEAR.get(key):
                emitted, label = rng.choice(NEAR[key]), pattern
            elif pattern == "insert" and NEAR.get(key):
                emitted, label = key + rng.choice(NEAR[key]), pattern
            elif pattern == "repeat":
                emitted, label = key * 2, pattern
            elif pattern == "hold":
                hold, label = hold * 3, pattern
            elif pattern == "modifier":
                emitted, label = key.upper(), pattern
            elif pattern == "transpose" and target[index:index + 2].isalpha() and len(target[index:index + 2]) == 2:
                expected = target[index:index + 2]
                if expected[0] != expected[1]:
                    emitted, label = expected[::-1], pattern
        delay = max(30, rng.gauss(profile.latency * (1.35 if difficult else 1), 28))
        clock += delay
        observations.append({"key": key, "previous": previous, "latency": delay,
                             "error": expected != emitted, "hold": hold if emitted else None})
        if label != "none":
            injected.append({"index": index, "kind": label, "expected": expected, "observed": emitted})
        for offset, symbol in enumerate(emitted):
            start = clock + offset * min(45, delay / 2)
            events.append({"kind": "down", "key": symbol, "ms": start, "repeat": label == "repeat" and offset > 0})
            if label != "repeat" or offset == len(emitted) - 1:
                events.append({"kind": "up", "key": symbol, "ms": start + hold, "repeat": False})
        output.append(emitted)
        index += len(expected)
        previous = expected[-1]
    typed = "".join(output)
    events.sort(key=lambda event: event["ms"])
    return {"target": target, "typed": typed, "injected": injected, "events": events,
            "observations": observations, "alignment": align(target, typed)[1],
            "elapsed_ms": max(clock, events[-1]["ms"] if events else 0)}


def demo_bounce_attempts(target):
    """Construct practice traces with deliberate doubles and distinct bounce gaps."""
    extra_gaps = {0: 85, target.index("l"): 65, target.index("r"): 40}
    for attempt in range(15):
        events, trace = [], []
        typed = ""
        clock = 0

        def stroke(key, gap):
            nonlocal clock, typed
            clock += gap
            code = "Space" if key == " " else "Key" + key.upper()
            events.append({"kind": "down", "key": key, "ms": clock})
            trace.append(events[-1] | {
                "code": code, "eligible": True, "at_end": True, "decision": "accepted", "threshold_ms": 0,
            })
            start = len(typed)
            typed += key
            trace.append({"kind": "edit", "key": "insertText", "ms": clock + 1,
                          "edit": {"start": start, "removed": "", "inserted": key, "after": typed}})
            clock += 55
            events.append({"kind": "up", "key": key, "ms": clock})
            trace.append(events[-1] | {"code": code})

        for index, key in enumerate(target):
            # A deliberate OO is faster than the staged T/L bounces, so
            # extending the global window would block intentional input.
            gap = 53 if key == "o" and index and target[index - 1] == "o" else 125
            stroke(key, gap + attempt % 3)
            if index in extra_gaps:
                stroke(key, extra_gaps[index] + attempt % 3)
        yield typed, clock - events[0]["ms"], events, trace
