"""Research-only physical keyboard generator with an independent scoring sidecar."""

from collections import Counter
from math import dist, isfinite
from random import Random


DEFAULT_CONFIG = {
    "fallback_same_key_ms": [30, 45, 65, 85, 100, 130, 180],
    "bounce_probability": .025,
    "enriched_probability": .22,
    "burst_probability": .15,
    "bounce_gap_multipliers": {"bounce_fast": .25, "bounce_overlap": 1, "bounce_slow": 2,
                               "key_invariant": 1, "enriched": 1},
    "repeat_delay_ms": 350,
    "repeat_period_ms": 65,
    "prolonged_probability": .01,
    "prolonged_hold_ms": [425, 700],
}
SCENARIOS = (
    "typical", "low_error", "high_error", "variable", "bounce_fast",
    "bounce_overlap", "bounce_slow", "key_invariant", "clean", "enriched",
    "os_repeat",
)
BOUNCE_SCENARIOS = {"bounce_fast", "bounce_overlap", "bounce_slow", "key_invariant", "enriched"}

KEYS = {chr(code): ("Key" + chr(code).upper(), False) for code in range(ord("a"), ord("z") + 1)}
KEYS.update({key.upper(): (code, True) for key, (code, _) in tuple(KEYS.items())})
for lower, upper, code in (
    ("1", "!", "Digit1"), ("2", "@", "Digit2"), ("3", "#", "Digit3"),
    ("4", "$", "Digit4"), ("5", "%", "Digit5"), ("6", "^", "Digit6"),
    ("7", "&", "Digit7"), ("8", "*", "Digit8"), ("9", "(", "Digit9"),
    ("0", ")", "Digit0"), ("`", "~", "Backquote"), ("-", "_", "Minus"),
    ("=", "+", "Equal"), ("[", "{", "BracketLeft"), ("]", "}", "BracketRight"),
    ("\\", "|", "Backslash"), (";", ":", "Semicolon"), ("'", '"', "Quote"),
    (",", "<", "Comma"), (".", ">", "Period"), ("/", "?", "Slash"),
):
    KEYS[lower] = code, False
    KEYS[upper] = code, True
KEYS[" "] = "Space", False
GLYPHS = {(code, shift): glyph for glyph, (code, shift) in KEYS.items()}
GLYPHS["Space", True] = " "
POSITIONS = {
    glyph: (column + offset, row)
    for row, (keys, offset) in enumerate((("qwertyuiop", 0), ("asdfghjkl", .25), ("zxcvbnm", .75)))
    for column, glyph in enumerate(keys)
}


def adjacent(left, right):
    left = POSITIONS.get(left.casefold())
    right = POSITIONS.get(right.casefold())
    return left is not None and right is not None and left != right and dist(left, right) <= 1.25


EDIT_NAMES = {
    "insert": "insertion", "extra": "insertion", "substitute": "substitution",
    "sub": "substitution", "omit": "deletion", "delete": "deletion",
    "swap": "transposition", "transpose": "transposition", "modifier": "capitalization",
    "case": "capitalization", "repeat": "duplicate", "adjacent": "adjacent_substitution",
    "neighbor": "adjacent_substitution", "nonadjacent": "nonadjacent_substitution",
}
EDIT_KINDS = {
    "insertion", "substitution", "deletion", "transposition", "capitalization",
    "duplicate", "adjacent_substitution", "nonadjacent_substitution",
}


def settings(config):
    options = DEFAULT_CONFIG | (config or {})
    for name in ("bounce_probability", "enriched_probability", "burst_probability", "prolonged_probability"):
        if not 0 <= options[name] <= 1:
            raise ValueError(f"{name} must be between zero and one")
    low, high = options["prolonged_hold_ms"]
    if not all(isfinite(value) for value in (low, high)) or not 0 <= low <= high:
        raise ValueError("prolonged_hold_ms must be a finite ordered interval")
    options["bounce_gap_multipliers"] = DEFAULT_CONFIG["bounce_gap_multipliers"] | options["bounce_gap_multipliers"]
    if any(not isfinite(value) or value < 0 for value in options["bounce_gap_multipliers"].values()):
        raise ValueError("bounce_gap_multipliers must be finite and nonnegative")
    for name in ("repeat_delay_ms", "repeat_period_ms"):
        if not isfinite(options[name]) or options[name] <= 0:
            raise ValueError(f"{name} must be positive and finite")
    sample = options["fallback_same_key_ms"]
    if not sample or any(not isfinite(value) or value < 0 for value in sample):
        raise ValueError("fallback_same_key_ms must supply at least one finite nonnegative interval")
    return options


def canonical_kind(kind):
    return EDIT_NAMES.get(kind, kind)


class TypingAttempt:
    def __init__(self, donor, rng, scenario, options):
        self.rng = rng
        self.scenario = scenario
        self.options = options
        self.pooled = donor.get("pooled") or {}
        self.blocks = [block for block in donor["blocks"] if block]
        if not self.blocks:
            raise ValueError("a donor needs at least one nonempty timing block")
        if any(not isfinite(hold) or not isfinite(gap) or min(hold, gap) <= 0
               for block in self.blocks for hold, gap in block):
            raise ValueError("timing blocks require finite positive hold and down-to-down values")
        self.block = iter(())
        self.own_same = self.usable_intervals(donor.get("same_key", ()))
        self.pooled_same = self.usable_intervals(self.pooled.get("same_key", ()))
        self.edits = self.edit_bank(donor.get("edits", {}))
        self.pooled_edits = self.edit_bank(self.pooled.get("edits", {}))
        self.repair_samples = donor.get("repairs") or []
        self.pooled_repairs = self.pooled.get("repairs") or []
        self.repair_rate = donor.get("repair_rate")
        if self.repair_rate is None:
            self.repair_rate = self.pooled.get("repair_rate", 0)
        self.rate = donor.get("rate")
        if self.rate is None:
            self.rate = self.pooled.get("rate", 0)
        self.cluster = donor.get("cluster_rate")
        for name, rate in (("rate", self.rate), ("repair_rate", self.repair_rate), ("cluster_rate", self.cluster)):
            if rate is not None and not 0 <= rate <= 1:
                raise ValueError(f"donor {name} must be a probability")
        self.clock = 0.0
        self.last_code = None
        self.key_releases = {}
        self.shift_stroke = None
        self.events = []
        self.truth = []
        self.fallbacks = Counter()
        if donor.get("rate") is None:
            self.fallbacks["error_rate_pooled" if "rate" in self.pooled else "error_rate_unavailable"] += 1
        if donor.get("repair_rate") is None and "repair_rate" in self.pooled:
            self.fallbacks["repair_rate_pooled"] += 1
        self.raw = []

    @staticmethod
    def usable_intervals(values):
        return [value for value in values if isfinite(value) and value >= 0]

    @staticmethod
    def edit_bank(edits):
        bank = []
        for kind, examples in edits.items():
            kind = canonical_kind(kind)
            if kind in EDIT_KINDS:
                bank.extend((kind, expected, observed) for expected, observed in examples
                            if expected != observed and all(glyph in KEYS for glyph in expected + observed))
        return bank

    def timing_pair(self):
        pair = next(self.block, None)
        if pair is None:
            self.block = iter(self.rng.choice(self.blocks))
            pair = next(self.block)
        return pair

    def same_key_gap(self):
        if self.own_same:
            return self.rng.choice(self.own_same)
        if self.pooled_same:
            self.fallbacks["same_key_pooled"] += 1
            return self.rng.choice(self.pooled_same)
        self.fallbacks["same_key_assumed"] += 1
        return self.rng.choice(self.options["fallback_same_key_ms"])

    def bounce_gap(self):
        return self.same_key_gap() * self.options["bounce_gap_multipliers"][self.scenario]

    def add_event(self, stamp, kind, code, key, stroke=None, repeat=False):
        event_id = f"e{len(self.events)}"
        self.events.append({
            "id": event_id,
            "stroke_id": event_id if stroke is None else stroke,
            "kind": kind,
            "code": code,
            "key": key,
            "ms": stamp,
            "repeat": repeat,
        })
        return event_id

    def add_truth(self, event, kind, span, expected, observed, phase="typing"):
        self.truth.append({
            "event_id": event,
            "kind": kind,
            "span": list(span),
            "expected": expected,
            "observed": observed,
            "phase": phase,
        })

    def stroke(self, glyph, label, span, expected, *, phase="typing", bounce=False, delay=None):
        code, shift = ("Backspace", False) if glyph == "Backspace" else KEYS[glyph]
        hold, gap = self.timing_pair()
        if self.scenario == "os_repeat" and phase == "typing" and self.rng.random() < self.options["prolonged_probability"]:
            hold = max(hold, self.rng.uniform(*self.options["prolonged_hold_ms"]))
        if delay is not None:
            gap = delay
        stamp = self.clock + gap
        release = self.key_releases.get(code)
        if bounce:
            stamp = release + self.bounce_gap()
        elif release is not None and (code == self.last_code or stamp < release):
            # Generic overlapping keys retain the donor DD pair. An overlapping
            # press of the same physical key must be scheduled after its release.
            if code in {"Backspace", "Space"}:
                self.fallbacks["same_key_nonletter_proxy"] += 1
            earliest = release + self.same_key_gap()
            if code == self.last_code and delay is None and earliest > self.clock:
                stamp = earliest
            else:
                stamp = max(stamp, earliest)
        if shift != (self.shift_stroke is not None):
            transition = self.clock + (stamp - self.clock) / 2
            if shift:
                self.shift_stroke = self.add_event(transition, "down", "ShiftLeft", "Shift")
            else:
                self.add_event(transition, "up", "ShiftLeft", "Shift", self.shift_stroke)
                self.shift_stroke = None
        stroke = self.add_event(stamp, "down", code, glyph)
        self.add_truth(stroke, label, span, expected, glyph, phase)
        if phase == "typing":
            self.raw.append(glyph)

        release = stamp + hold
        if self.scenario == "os_repeat" and phase == "typing":
            # Finish a repeating hold before the next text action in this
            # device stress condition so original and repaired replay agree.
            tick = stamp + self.options["repeat_delay_ms"]
            while tick < release:
                event = self.add_event(tick, "down", code, glyph, stroke, repeat=True)
                self.add_truth(event, "held_repeat", span, expected, glyph, phase)
                self.raw.append(glyph)
                tick += self.options["repeat_period_ms"]
            if hold > self.options["repeat_delay_ms"]:
                self.clock = release
            else:
                self.clock = stamp
        else:
            self.clock = stamp
        self.add_event(release, "up", code, glyph, stroke)
        self.key_releases[code] = release
        self.last_code = code

    def applicable_edit(self, text, position):
        char = text[position]
        active = self.edits
        if not active:
            active = self.pooled_edits
            if active:
                self.fallbacks["edits_pooled"] += 1
        if not active:
            self.fallbacks["edits_unsupported"] += 1
            return "intentional", char, char

        # Sample mechanism from the donor's observed mix. Re-use a recorded
        # mapping on matching target strings. Unseen substitutions use a
        # same-class mapping from the pooled bank, then an explicit fallback.
        chosen, sampled_expected, sampled_observed = self.rng.choice(active)
        substitution = chosen in {"substitution", "adjacent_substitution", "nonadjacent_substitution"}
        nearby = chosen == "adjacent_substitution" or adjacent(sampled_expected, sampled_observed)
        if chosen == "nonadjacent_substitution":
            nearby = False
        for bank in (active, self.pooled_edits):
            compatible = [(want, saw) for kind, want, saw in bank
                          if kind == chosen and want and text.startswith(want, position)
                          and (not substitution or adjacent(want, saw) == nearby)]
            if compatible:
                if bank is self.pooled_edits and bank is not active:
                    self.fallbacks["edit_mapping_pooled"] += 1
                want, saw = self.rng.choice(compatible)
                return chosen, want, saw

        examples = [(want, saw) for kind, want, saw in active if kind == chosen]
        if chosen == "deletion":
            return chosen, char, ""
        if chosen == "transposition" and position + 1 < len(text) and text[position + 1] != char:
            span = text[position:position + 2]
            return chosen, span, span[::-1]
        if chosen == "capitalization" and char.isalpha():
            return chosen, char, char.swapcase()
        if chosen == "duplicate":
            return chosen, char, char * 2
        if chosen == "insertion":
            extra = [saw for want, saw in examples if not want and saw]
            if extra:
                self.fallbacks["insertion_generic_anchor"] += 1
                return chosen, char, self.rng.choice(extra) + char
        if substitution:
            candidate = [saw for _, saw in examples if len(saw) == 1 and saw != char and adjacent(char, saw) == nearby]
            if not candidate and char.casefold() in POSITIONS:
                candidate = [key.upper() if char.isupper() else key for key in POSITIONS
                             if key != char.casefold() and adjacent(char, key) == nearby]
            if candidate:
                self.fallbacks["substitution_geometry_proxy"] += 1
                return chosen, char, self.rng.choice(candidate)
        self.fallbacks["edit_mapping_unsupported"] += 1
        return "intentional", char, char

    def emit_text(self, kind, wanted, observed, span):
        if not observed:
            self.clock += self.timing_pair()[1]
            self.add_truth(None, kind, span, wanted, observed)
        for index, glyph in enumerate(observed):
            label = kind
            if kind in {"duplicate", "insertion"} and (
                observed.startswith(wanted) and index < len(wanted)
                or observed.endswith(wanted) and not observed.startswith(wanted) and index >= len(observed) - len(wanted)
            ):
                label = "intentional"
            self.stroke(glyph, label, span, wanted)

    def repair(self, kind, wanted, observed, span):
        if not self.repair_rate or self.rng.random() >= self.repair_rate:
            return
        for bank in (self.repair_samples, self.pooled_repairs):
            delays = [sample["delay_ms"] for sample in bank
                      if canonical_kind(sample.get("kind", kind)) == kind
                      and sample.get("delay_ms") is not None and isfinite(sample["delay_ms"])
                      and sample["delay_ms"] > 0]
            if delays:
                if bank is self.pooled_repairs:
                    self.fallbacks["repair_template_pooled"] += 1
                break
        else:
            self.fallbacks["repair_template_unsupported"] += 1
            return
        delay = self.rng.choice(delays)
        # Apply the measured repair delay to a local, tail-only correction.
        # Extra correct glyphs erased in a historical repair are not inferred.
        prefix = 0
        while prefix < min(len(wanted), len(observed)) and wanted[prefix] == observed[prefix]:
            prefix += 1
        actions = ["Backspace"] * (len(observed) - prefix) + list(wanted[prefix:])
        for action in actions:
            self.stroke(action, "repair", span, wanted, phase="repair", delay=delay)
            delay = None

    def finish(self):
        if self.shift_stroke is not None:
            stamp = max(event["ms"] for event in self.events)
            self.add_event(stamp, "up", "ShiftLeft", "Shift", self.shift_stroke)
        self.events.sort(key=lambda event: (event["ms"], event["kind"] != "up"))
        shifted = False
        for event in self.events:
            if event["code"] == "ShiftLeft":
                shifted = event["kind"] == "down"
            elif event["kind"] == "up":
                event["key"] = GLYPHS.get((event["code"], shifted), event["key"])
            event["shift"] = shifted


def replay(events):
    """Render unassisted tail edits from observable events alone."""
    text = []
    for event in events:
        if event["kind"] != "down":
            continue
        if event["key"] == "Backspace":
            if text:
                text.pop()
        elif len(event["key"]) == 1:
            text.append(event["key"])
    return "".join(text)


def generate(target, donor, seed, scenario="typical", config=None):
    """Generate physical events independently of AdaType assistance and evaluation."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown motor simulator scenario: {scenario}")
    if any(glyph not in KEYS for glyph in target):
        raise ValueError("target has a character outside the US keyboard simulation layout")
    options = settings(config)
    rng = Random(seed)
    run = TypingAttempt(donor, rng, scenario, options)
    position = 0
    previous_error = False
    while position < len(target):
        char = target[position]
        rate = run.rate
        if run.cluster is not None and 0 < rate < 1:
            rate = run.cluster if previous_error else min(1, rate * (1 - run.cluster) / (1 - rate))
        if scenario != "clean" and rate and rng.random() < rate:
            kind, wanted, observed = run.applicable_edit(target, position)
        else:
            kind, wanted, observed = "intentional", char, char
        span = position, position + len(wanted)
        run.emit_text(kind, wanted, observed, span)

        probability = options["enriched_probability"] if scenario == "enriched" else options["bounce_probability"]
        if scenario in BOUNCE_SCENARIOS and kind == "intentional" and char.isascii() and char.isalpha():
            if rng.random() < probability:
                burst_size = 1 + rng.randint(1, 2) if rng.random() < options["burst_probability"] else 1
                for _ in range(burst_size):
                    run.stroke(char, "bounce", span, wanted, bounce=True)
        if kind != "intentional" and scenario != "os_repeat":
            run.repair(kind, wanted, observed, span)
        previous_error = kind != "intentional"
        position = span[1]

    run.finish()
    return {
        "target": target,
        "raw_text": "".join(run.raw),
        "first_text": "".join(run.raw),
        "final_text": replay(run.events),
        "events": run.events,
        "truth": run.truth,
        "fallbacks": dict(run.fallbacks),
        "scenario": scenario,
        "donor": donor.get("person"),
        "profile": {
            "person": donor.get("person"),
            "error_rate": run.rate,
            "repair_rate": run.repair_rate,
            "cluster_rate": run.cluster,
            "blocks": len(run.blocks),
            "same_key_samples": len(run.own_same),
        },
    }


def verify(attempt):
    """Raise on an invalid generated attempt; return True after exact replay."""
    events = attempt["events"]
    held = {}
    shifted = False
    ids = set()
    strokes = set()
    last = 0.0
    for event in events:
        stamp, code, kind = event["ms"], event["code"], event["kind"]
        stroke, repeat = event["stroke_id"], event["repeat"]
        if not isfinite(stamp) or stamp < last or event["id"] in ids:
            raise ValueError("event timestamps or IDs are invalid")
        ids.add(event["id"])
        last = stamp
        if kind == "up":
            if repeat or code not in held or held.pop(code) != stroke:
                raise ValueError("unpaired physical release")
        elif kind == "down" and repeat:
            if code not in held or held[code] != stroke or code == "ShiftLeft":
                raise ValueError("OS repeat without a held physical key")
        elif kind == "down":
            if code in held or stroke in strokes:
                raise ValueError("overlapping physical press of the same key")
            strokes.add(stroke)
            held[code] = stroke
        else:
            raise ValueError("invalid event kind")
        if code == "ShiftLeft":
            shifted = kind == "down"
        elif kind == "down" and code != "Backspace" and GLYPHS.get((code, shifted)) != event["key"]:
            raise ValueError("incorrect physical code, key and modifier combination")
        if event["shift"] != shifted:
            raise ValueError("incorrect modifier state")
    if held or replay(events) != attempt["final_text"]:
        raise ValueError("unreleased key or replay mismatch")
    down = {event["id"]: event["key"] for event in events if event["kind"] == "down" and event["code"] != "ShiftLeft"}
    observed_truth = [row for row in attempt["truth"] if row["event_id"] is not None]
    if len(observed_truth) != len(down) or {row["event_id"] for row in observed_truth} != down.keys():
        raise ValueError("truth event IDs do not match physical actions")
    if any(down[row["event_id"]] != row["observed"] for row in observed_truth):
        raise ValueError("truth does not match physical actions")
    if "".join(down[row["event_id"]] for row in observed_truth if row["phase"] == "typing") != attempt["raw_text"]:
        raise ValueError("first-pass replay mismatch")
    return True
