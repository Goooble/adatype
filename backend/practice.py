"""Exposure-aware exercise selection from consented practice summaries."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
from statistics import mean, median

from phrases import PRACTICE_PHRASES
from typing_model import POSITIONS, align

ACTIVE_GAP_MS = 2000
DURATION_BUDGET_MS = 10_000
RECENT_ATTEMPTS = 8


def is_letter(key):
    return key.lower() in POSITIONS


def text_evidence(target, raw):
    if not raw.strip():
        return Counter(), Counter()
    _, steps = align(target, raw, prefix=True)
    attempted = "".join(expected for expected, _ in steps)
    errors, case_misses = set(), set()
    position = 0
    for expected, observed in steps:
        if expected != observed:
            if expected:
                errors.update(range(position, position + len(expected)))
                if expected.isupper() and observed == expected.lower():
                    case_misses.add(position)
            elif observed and is_letter(observed):
                # Attach an extra press to the adjacent letter, once per position.
                for adjacent in (position - 1, position):
                    if 0 <= adjacent < len(attempted) and is_letter(attempted[adjacent]):
                        errors.add(adjacent)
                        break
        position += len(expected)

    exposures, misses = Counter(), Counter()
    for index, literal in enumerate(attempted):
        if not is_letter(literal):
            continue
        key = literal.lower()
        exposures[key] += 1
        misses[key] += index in errors
        if index and is_letter(attempted[index - 1]):
            pair = attempted[index - 1].lower() + key
            exposures[pair] += 1
            misses[pair] += index in errors
        if literal.isupper():
            exposures["shift"] += 1
            misses["shift"] += index in case_misses
    return exposures, misses


def timing_evidence(events):
    gaps, transitions = [], defaultdict(list)
    previous = None
    held, repeated = set(), set()
    letters, repeats = Counter(), Counter()
    for event in events:
        kind, key = event["kind"], event["key"].lower()
        if kind == "boundary":
            previous = None
            held.clear()
            repeated.clear()
        elif kind == "up":
            held.discard(key)
            repeated.discard(key)
        elif kind == "down":
            if event.get("repeat"):
                if key in held and key not in repeated:
                    repeated.add(key)
                    repeats[key] += 1
                continue
            if key not in POSITIONS and key != " ":
                if key != "shift":
                    previous = None
                continue
            stamp = event["ms"]
            if key in POSITIONS:
                held.add(key)
                repeated.discard(key)
                letters[key] += 1
            if previous:
                prior_key, prior_stamp = previous
                gap = stamp - prior_stamp
                if 15 <= gap <= ACTIVE_GAP_MS:
                    gaps.append(gap)
                    if prior_key in POSITIONS and key in POSITIONS:
                        transitions[prior_key + key].append(gap)
            previous = key, stamp

    pace = median(gaps) if len(gaps) >= 4 else None
    variation = None
    if len(gaps) >= 8:
        ordered = sorted(gaps)
        variation = (ordered[int(.9 * (len(ordered) - 1))] - pace) / pace
    return {
        "pace": pace, "variation": variation,
        "timings": {pair: [median(values), len(values)] for pair, values in transitions.items()},
        "letter_presses": letters.total(), "held_repeats": repeats.total(),
        "repeat_keys": {key: [repeats[key], count] for key, count in letters.items()},
    }


def practice_stats(target, raw, events, corrections, assistance_actions=0):
    excluded = any(event["kind"] == "boundary" and event["key"] in {"paste", "composition"}
                   for event in events)
    if excluded:
        return None
    exposure, errors = text_evidence(target, raw)
    return {
        "exposure": exposure, "errors": errors, "corrections": corrections,
        "assistance_actions": assistance_actions,
        **timing_evidence(events),
    }


@lru_cache(maxsize=1)
def pooled_practice():
    return json.loads(Path(__file__).with_name("practice-priors.json").read_text())


def shrink(observed, n, prior, strength):
    return (observed + prior * strength) / (n + strength)


@dataclass
class DifficultyProfile:
    attempts: int
    exposure: Counter
    errors: Counter
    timings: dict
    rates: dict
    pace: float
    observed_pace: bool
    variation: float
    repair_rate: float
    repeat_rate: float

    @property
    def budget(self):
        burden = min(.45, .20 * max(0, self.variation - .55) + 2 * self.repair_rate + 2 * self.repeat_rate)
        return DURATION_BUDGET_MS * (1 - burden)

    def rate(self, feature):
        return shrink(self.errors[feature], self.exposure[feature], self.rates[feature_kind(feature)], 12)

    def gap_excess(self, pair):
        total, n = self.timings.get(pair, (0, 0))
        gap = shrink(total, n, self.pace, 8)
        return min(.5, max(0, gap / self.pace - 1))


def feature_kind(feature):
    if feature.startswith("repeat:"):
        return "repeat"
    return "modifier" if feature == "shift" else "letter" if len(feature) == 1 else "transition"


def build_profile(history, priors=None):
    priors = pooled_practice() if priors is None else priors
    exposure, errors, totals, counts = Counter(), Counter(), Counter(), Counter()
    recent_pace, recent_variation = [], []
    repairs = repeats = physical = attempts = 0
    for row in history:
        stats = row.get("practice")
        if not stats or not (stats["exposure"] or stats["letter_presses"]):
            continue
        attempts += 1
        recent = attempts <= RECENT_ATTEMPTS
        weight = 1 if recent else .35
        for feature, n in stats["exposure"].items():
            exposure[feature] += weight * n
            errors[feature] += weight * stats["errors"].get(feature, 0)
        for key, (episodes, n) in stats["repeat_keys"].items():
            exposure["repeat:" + key] += weight * n
            errors["repeat:" + key] += weight * episodes
        for pair, (gap, n) in stats["timings"].items():
            totals[pair] += weight * gap * n
            counts[pair] += weight * n
        if recent:
            if stats["pace"] is not None:
                recent_pace.append(stats["pace"])
            if stats["variation"] is not None:
                recent_variation.append(stats["variation"])
        repairs += weight * (stats["corrections"] + .5 * stats["assistance_actions"])
        repeats += weight * stats["held_repeats"]
        physical += weight * stats["letter_presses"]

    exposures_by_kind, errors_by_kind = Counter(), Counter()
    for feature, n in exposure.items():
        kind = feature_kind(feature)
        exposures_by_kind[kind] += n
        errors_by_kind[kind] += errors[feature]
    rates = {kind: shrink(errors_by_kind[kind], exposures_by_kind[kind], prior, 60)
             for kind, prior in priors["error_rates"].items()}
    repeat_rate = shrink(repeats, physical, priors["repeat_rate"], 60)
    rates["repeat"] = repeat_rate
    return DifficultyProfile(
        attempts, exposure, errors, {pair: (total, counts[pair]) for pair, total in totals.items()},
        rates, median(recent_pace) if recent_pace else priors["pace"], bool(recent_pace),
        median(recent_variation) if recent_variation else priors["variation"],
        shrink(repairs, exposures_by_kind["letter"], priors["repair_rate"], 60),
        repeat_rate,
    )


def recommend(history, strategy, avoid="", skip=-1, prompts=PRACTICE_PHRASES, priors=None):
    allowed = [index for index, phrase in enumerate(prompts)
               if phrase and not set(phrase.lower()).intersection(avoid)]
    if not allowed:
        return None
    profile = build_profile(history, priors)
    visits = Counter(row["phrase_id"] for row in history)
    recent = {row["phrase_id"] for row in history[:4]}
    eligible = [i for i in allowed if i not in recent and i != skip]
    eligible = eligible or [i for i in allowed if i != skip] or allowed

    def ordered(index):
        previous = skip if skip >= 0 else history[0]["phrase_id"] if history else -1
        return (index - previous - 1) % len(prompts)

    def duration(phrase):
        return profile.pace * (len(phrase) - 1)

    def response(index, reason):
        phrase = prompts[index]
        return {"id": index, "text": phrase, "reason": reason,
                "estimated_seconds": round(duration(phrase) / 1000, 1) if profile.observed_pace else None}

    if profile.attempts < 3 or strategy == "fixed":
        index = min(eligible, key=ordered)
        return response(index, "Calibration" if profile.attempts < 3 else "Fixed practice")

    if strategy == "adaptive" and profile.observed_pace:
        # A high predicted difficulty should not override a substantial pace mismatch.
        shortest = min(duration(prompts[i]) for i in eligible)
        limit = 1.2 * max(profile.budget, shortest)
        eligible = [i for i in eligible if duration(prompts[i]) <= limit]

    def focus(phrase):
        lower = phrase.lower()
        keys = [key for key in lower if is_letter(key)]
        pairs = [a + b for a, b in zip(lower, lower[1:]) if is_letter(a) and is_letter(b)]
        letter = mean(max(0, profile.rate(k) - profile.rates["letter"])
                      + .25 * max(0, profile.rate("repeat:" + k) - profile.repeat_rate) for k in keys)
        transition = mean(max(0, profile.rate(p) - profile.rates["transition"]) + .15 * profile.gap_excess(p)
                          for p in pairs) if pairs else 0
        modifier = min(1, sum(key.isupper() for key in phrase)) * max(0, profile.rate("shift") -
                                                                      profile.rates["modifier"])
        exploration = mean(8 / (profile.exposure[k] + 8) for k in keys)
        return letter, transition, modifier, exploration

    def score(index):
        phrase = prompts[index]
        if strategy == "weak":
            return mean(profile.rate(key.lower()) for key in phrase if is_letter(key))
        letter, transition, modifier, exploration = focus(phrase)
        over_budget = max(0, duration(phrase) / profile.budget - 1)
        return letter + .6 * transition + .4 * modifier + .025 * exploration - .25 * over_budget - .008 * visits[index]

    index = max(eligible, key=lambda item: (score(item), -ordered(item)))
    if strategy == "weak":
        return response(index, "Weak-key practice")
    letter, transition, modifier, _ = focus(prompts[index])
    strongest = max((letter, "Adaptive practice · difficult letters"),
                    (.6 * transition, "Adaptive practice · difficult key transitions"),
                    (.4 * modifier, "Adaptive practice · capital letters"))
    if strongest[0] >= .015:
        reason = strongest[1]
    elif profile.observed_pace:
        reason = "Adaptive practice · matched to recent pace"
    else:
        reason = "Adaptive practice · varied key coverage"
    return response(index, reason)
