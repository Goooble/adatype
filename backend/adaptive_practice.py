"""Raw typing evidence, exercise choice, and learning for live profiles."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import sqrt
from statistics import median

from bounce import exact_matches, physical_text
from practice_words import INTENSITIES, WordPool, word_feature, vocabulary
from typing_model import align

TARGET_LABELS = {"error": "letter", "gap": "transition", "hold": "key release",
                 "repeat": "repeat control", "insert": "extra presses in"}
DIMENSION = 6 + len(TARGET_LABELS)
ALPHA = .1
HISTORY_LIMIT = 20
RECENT_PROMPTS = 4
PAUSE_BOUNDARIES = {"pause", "blur", "hidden"}
MIN_RATE_N = 12
MIN_RATE_EVENTS = 3
MIN_TIMING_N = 8
RATE_FLOOR = .05
TIMING_FLOOR = 25
MIN_PROBE_N = 2
# Dhakal et al. (CHI 2018) exclude intervals longer than five seconds.
MAX_IKI_MS = 5_000
CHARACTERS_PER_WORD = 5
MS_PER_MINUTE = 60_000


def letter(glyph):
    return len(glyph) == 1 and "a" <= glyph.lower() <= "z"


def clip(value, low=-1, high=1):
    return min(high, max(low, value))


def singleton(text, pos):
    return letter(text[pos]) and text[pos-1:pos] != text[pos] and text[pos+1:pos+2] != text[pos]


def key_timing(events):
    holds, gaps, suppressed = {}, {}, {}
    pressed = {}
    previous = None
    for index, event in enumerate(events):
        kind, code = event["kind"], event.get("code")
        if kind == "boundary":
            pressed.clear()
            previous = None
        elif kind == "up":
            start = pressed.pop(code, None)
            if start is not None:
                duration = event["ms"] - events[start]["ms"]
                if duration > 0:
                    holds[start] = index, duration
        elif kind == "down" and event.get("eligible"):
            if event.get("repeat"):
                if event.get("decision") == "held" and code in pressed:
                    suppressed.setdefault(pressed[code], index)
                # An extra generated character interrupts consecutive strokes.
                previous = None
                continue
            pressed[code] = index
            if previous is not None:
                interval = event["ms"] - events[previous]["ms"]
                if 0 < interval <= MAX_IKI_MS:
                    gaps[index] = previous, interval
            previous = index
    return holds, gaps, suppressed


@dataclass
class RawTrace:
    events: list
    tokens: list
    erased_at: dict
    corrections: dict
    holds: dict
    gaps: dict
    suppressed: dict


def read_trace(trace):
    if not trace or trace["truncated"]:
        return None
    events = trace["events"]
    if any(event["kind"] == "boundary" and event["key"] in {"paste", "composition"}
           for event in events):
        return None
    replay = {"corrections": {}, "erased_at": {}}
    tokens, _, unsupported = physical_text(events, replay=replay)
    if unsupported or not any(letter(glyph) for _, glyph in tokens):
        return None
    holds, gaps, suppressed = key_timing(events)
    return RawTrace(events, tokens, replay["erased_at"], replay["corrections"], holds, gaps, suppressed)


def measure(target, trace, *, first=0, stop=None, prefix=False):
    """Align surviving physical input and attribute repairs against exact anchors."""
    stop = len(trace.events) if stop is None else stop
    tokens = [(event, key) for event, key in trace.tokens if first <= event < stop]
    survivors = [(event, key) for event, key in tokens if event not in trace.erased_at]
    observed = "".join(key for _, key in survivors)
    distance, steps = align(target, observed, prefix=prefix)
    attempted = sum(len(expected) for expected, _ in steps)
    matches = exact_matches(target, observed, prefix=prefix)
    anchors = {position: survivors[i][0] for i, position in matches.items()}
    positions_by_event = {event: position for position, event in anchors.items()}
    exact_events = sorted(positions_by_event)
    exposure, errors, contexts = Counter(), Counter(), Counter()
    samples = defaultdict(list)
    missed, repaired, repeats, extra_events, held_extras = set(), set(), set(), set(), set()
    insertions, repaired_insertions = set(), set()
    lower = target.lower()

    position = 0
    observed_position = 0
    for expected, actual in steps:
        if expected != actual and expected:
            missed.update(range(position, position + len(expected)))
        elif not expected and actual:
            extra_events.update(event for event, _ in survivors[observed_position:observed_position + len(actual)])
        position += len(expected)
        observed_position += len(actual)

    for pos, key in enumerate(lower[:attempted]):
        if letter(key):
            exposure["error:" + key] += 1
        event = anchors.get(pos)
        if event is None or not letter(key):
            continue
        if singleton(lower, pos):
            exposure["repeat:" + key] += 1
            # The suppression onset is an episode, even if the browser sent
            # several repeating keydowns for the same physical press.
            if first <= trace.suppressed.get(event, -1) < stop:
                repeats.add(pos)
                held_extras.add(pos)
        hold = trace.holds.get(event)
        if hold and hold[0] < stop:
            samples["hold:" + key].append(hold[1])
        preceding = anchors.get(pos - 1)
        if preceding is not None and pos and letter(lower[pos - 1]):
            pair = lower[pos - 1:pos + 1]
            contexts[pair] += 1
            gap = trace.gaps.get(event)
            if gap and gap[0] == preceding:
                samples["gap:" + pair].append(gap[1])

    # Same-glyph runs can be ambiguous at the stroke level. Exact outside
    # anchors can still establish that a run contains one intended singleton.
    start = 0
    while start < len(observed):
        end = start + 1
        while end < len(observed) and observed[end] == observed[start]:
            end += 1
        left = matches.get(start - 1, -1 if start == 0 else None)
        right = matches.get(end, len(target) if end == len(observed) and attempted == len(target) else None)
        if (end - start > 1 and left is not None and right == left + 2
                and singleton(lower, left + 1) and target[left + 1] == observed[start]
                and len({trace.events[event].get("code") for event, _ in survivors[start:end]}) == 1):
            pos = left + 1
            if pos not in anchors:
                exposure["repeat:" + lower[pos]] += 1
            repeats.add(pos)
            extra_events.difference_update(event for event, _ in survivors[start:end])
            first_event = survivors[start][0]
            hold = trace.holds.get(first_event)
            if hold and hold[0] < stop and pos not in anchors:
                samples["hold:" + lower[pos]].append(hold[1])
        start = end

    # If a repair removes an extra glyph and a correctly typed neighbour,
    # the erased neighbour can distinguish insertion from immediate replacement.
    erased_by_glyph = defaultdict(list)
    for event, glyph in tokens:
        if event in trace.erased_at:
            erased_by_glyph[glyph].append(event)
    for event, glyph in tokens:
        erased = event in trace.erased_at
        if (not erased and event not in extra_events) or not letter(glyph):
            continue
        index = bisect_left(exact_events, event)
        left = positions_by_event[exact_events[index - 1]] if index else -1
        right = positions_by_event[exact_events[index]] if index < len(exact_events) else None
        if erased and left >= 0 and singleton(lower, left) and glyph.lower() == lower[left] and (
                right == left + 1 or (right is None and left == len(target) - 1 and not prefix)):
            repeats.add(left)
            repaired.add(left)
        elif left >= 0 and right == left + 1 and letter(lower[left]) and letter(lower[right]):
            insertion = glyph.lower(), left, right
            if not erased:
                insertions.add(insertion)
            elif glyph != target[right]:
                typed_right = erased_by_glyph[target[right]]
                neighbour = bisect_right(typed_right, event)
                if neighbour < len(typed_right) and typed_right[neighbour] < trace.erased_at[event] < anchors[right]:
                    insertions.add(insertion)
                    repaired_insertions.add(insertion)
                elif trace.erased_at[event] < anchors[right] and right not in missed:
                    missed.add(right)
                    repaired.add(right)
        elif erased and left == -1 and right == 0 and glyph != target[0]:
            missed.add(0)
            repaired.add(0)

    for position in missed:
        if letter(lower[position]):
            errors["error:" + lower[position]] += 1
    for position in repeats:
        errors["repeat:" + lower[position]] += 1
    for glyph, left, right in insertions:
        errors[f"insert:{glyph}:{lower[left:right+1]}"] += 1
    return {
        "n": dict(exposure), "errors": dict(errors), "contexts": dict(contexts),
        "samples": dict(samples), "distance": distance + len(repaired | held_extras) + len(repaired_insertions),
        "anchors": anchors, "attempted": attempted,
    }


def evidence_and_reward(target, trace_payload, issued, completion):
    trace = read_trace(trace_payload)
    if trace is None:
        return None, None
    raw = measure(target, trace, prefix=completion != "automatic")
    reward = assess(target, trace, issued, raw) if issued and issued.get("target") else None
    evidence = {key: raw[key] for key in ("n", "errors", "contexts", "samples")}
    evidence["version"] = 1
    return evidence, reward


def observation(evidence, target, reference=0):
    kind = target.split(":")[0]
    if kind in {"gap", "hold"}:
        values = evidence["samples"].get(target, [])
        value = median(values) if values else 0
        return len(values), max(0, value - reference)
    n = (evidence["contexts"].get(target.split(":")[-1], 0) if kind == "insert"
         else evidence["n"].get(target, 0))
    return n, evidence["errors"].get(target, 0) / max(n, 1)


def assess(target, trace, issued, raw):
    first_stroke, last_stroke = trace.tokens[0][0], trace.tokens[-1][0]
    if any(event["kind"] == "boundary" and event["key"] == "assistance-settings"
           for event in trace.events[first_stroke:last_stroke + 1]):
        return None
    anchors = raw["anchors"]
    before_span, after_span = issued["spans"]
    before_stop, after_first = anchors.get(before_span[1]), anchors.get(after_span[0] - 1)
    if before_stop is None or after_first is None or raw["attempted"] < len(target):
        return None
    blocks = []
    for (start, end), first, stop in ((before_span, 0, before_stop),
                                     (after_span, after_first + 1, len(trace.events))):
        strokes = [event for event, _ in trace.tokens if first <= event < stop]
        if not strokes:
            return None
        ends = strokes + [trace.erased_at[event] for event in strokes if event in trace.erased_at]
        ends.extend(trace.suppressed[event] for event in strokes if event in trace.suppressed)
        last = max(ends)
        if last >= stop or any(event["kind"] == "boundary" and event["key"] in PAUSE_BOUNDARIES
                               for event in trace.events[strokes[0]:last + 1]):
            return None
        if any(any(first <= stroke < stop for stroke in touched) or strokes[0] <= event <= last
               for event, touched in trace.corrections.items()):
            return None
        duration = trace.events[last]["ms"] - trace.events[strokes[0]]["ms"]
        if duration <= 0:
            return None
        measured = measure(target[start:end], trace, first=first, stop=stop)
        n, value = observation(measured, issued["target"], issued.get("reference", 0))
        if n < MIN_PROBE_N:
            return None
        accuracy = clip(1 - measured["distance"] / (end - start), 0, 1)
        transcribed = sum(stroke not in trace.erased_at and trace.events[stroke].get("decision") != "bounce"
                          for stroke in strokes)
        speed = transcribed * MS_PER_MINUTE / (CHARACTERS_PER_WORD * duration)
        blocks.append((value, accuracy, speed))
    return reward_for(issued["target"], *blocks)


def reward_for(target, before, after):
    floor = TIMING_FLOOR if target.startswith(("gap:", "hold:")) else RATE_FLOOR
    target_gain = clip((before[0] - after[0]) / max(before[0], floor))
    accuracy_gain = clip((after[1] - before[1]) / .1)
    speed_gain = clip((after[2] - before[2]) / max(before[2], 1))
    if accuracy_gain < 0:
        speed_gain = min(0, speed_gain)
    return {"value": .7 * target_gain + .2 * accuracy_gain + .1 * speed_gain,
            "target_gain": target_gain}


@dataclass
class Weakness:
    target: str
    severity: float
    n: int
    reference: float = 0


def pool_evidence(rows):
    n, errors, contexts = Counter(), Counter(), Counter()
    samples = defaultdict(list)
    for row in rows:
        n.update(row["n"])
        errors.update(row["errors"])
        contexts.update(row["contexts"])
        for key, values in row["samples"].items():
            samples[key].extend(values)

    return n, errors, contexts, samples


def recent_evidence(history):
    return [row["adaptive_evidence"] for row in history
            if row.get("adaptive_evidence", {}).get("version") == 1
            and row.get("timing_method") != "simulated"][:HISTORY_LIMIT]


def feature_summary(history):
    evidence = recent_evidence(history)
    n, errors, contexts, samples = pool_evidence(evidence)

    def timing(key):
        values = samples.get(key, [])
        return {"samples": len(values), "median_ms": median(values) if values else None}

    keys = [{
        "letter": key,
        "attempted": n["error:" + key],
        "errors": errors["error:" + key],
        "repeat_opportunities": n["repeat:" + key],
        "repeats": errors["repeat:" + key],
        "hold": timing("hold:" + key),
    } for key in "abcdefghijklmnopqrstuvwxyz"]
    insertions = Counter()
    for feature, count in errors.items():
        if feature.startswith("insert:"):
            _, glyph, pair = feature.split(":")
            insertions[pair, glyph] += count

    return {
        "attempts": len(evidence),
        "attempt_limit": HISTORY_LIMIT,
        "keys": keys,
        "transitions": [
            {"pair": pair, "gap": timing("gap:" + pair)} for pair in sorted(contexts)
        ],
        "insertions": [
            {"pair": pair, "letter": glyph, "count": count, "opportunities": contexts[pair]}
            for (pair, glyph), count in sorted(insertions.items(), key=lambda row: (-row[1], row[0]))
        ],
    }


def infer(rows):
    n, errors, contexts, samples = pool_evidence(rows)
    weaknesses = []
    reliable_repeats = set()
    for kind in ("error", "repeat", "insert"):
        hits = {key: count for key, count in errors.items() if key.startswith(kind + ":")}
        # Each encountered context is an opportunity for a contextual insertion.
        opportunities = sum(contexts.values()) if kind == "insert" else sum(
            count for key, count in n.items() if key.startswith(kind + ":"))
        baseline = sum(hits.values()) / max(opportunities, 1)
        for key, count in hits.items():
            seen = contexts[key.split(":")[-1]] if kind == "insert" else n[key]
            if seen < MIN_RATE_N or count < MIN_RATE_EVENTS:
                continue
            rate = (count + baseline * MIN_RATE_N) / (seen + MIN_RATE_N)
            excess = rate - baseline
            if excess >= RATE_FLOOR:
                weaknesses.append(Weakness(key, clip(excess / max(baseline, RATE_FLOOR), 0, 1), seen))
                if kind == "repeat":
                    reliable_repeats.add(key.split(":")[1])

    pace = None
    for kind in ("gap", "hold"):
        group = {key: values for key, values in samples.items() if key.startswith(kind + ":")}
        pooled = [value for values in group.values() for value in values]
        if not pooled:
            continue
        reference = median(pooled)
        if kind == "gap":
            pace = reference
        for key, values in group.items():
            if len(values) < MIN_TIMING_N or (kind == "hold" and key.split(":")[1] not in reliable_repeats):
                continue
            excess = median(values) / reference - 1
            if excess >= .25:
                weaknesses.append(Weakness(key, clip(excess, 0, 1), len(values), reference if kind == "hold" else 0))
    return sorted(weaknesses, key=lambda item: (-item.severity, -item.n, item.target)), pace


def new_model():
    return {"A": [[float(i == j) for j in range(DIMENSION)] for i in range(DIMENSION)],
            "b": [0.] * DIMENSION, "updates": 0}


def update(model, features, reward):
    for i, value in enumerate(features):
        model["b"][i] += reward * value
        for j, other in enumerate(features):
            model["A"][i][j] += value * other
    model["updates"] += 1


def cholesky(matrix):
    lower = [[0.] * DIMENSION for _ in range(DIMENSION)]
    for i in range(DIMENSION):
        for j in range(i + 1):
            residual = matrix[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))
            lower[i][j] = sqrt(residual) if i == j else residual / lower[j][j]
    return lower


def forward_solve(lower, vector):
    solved = []
    for i, row in enumerate(lower):
        solved.append((vector[i] - sum(row[j] * value for j, value in enumerate(solved))) / row[i])
    return solved


def score(lower, projected_b, features):
    projected_x = forward_solve(lower, features)
    return (sum(x * b for x, b in zip(projected_x, projected_b)) +
            ALPHA * sqrt(sum(x * x for x in projected_x)))


def exposure_share(target, words):
    if not words:
        return 0
    _, index = vocabulary()
    matches = {word for word, _ in index.get(word_feature(target), ())}
    return sum(word in matches for word in words) / len(words)


def explain_target(prompt, evidence):
    target = prompt["target"]
    feature = target.split(":", 1)[0]
    match_kind, focus = word_feature(target)
    n, errors, contexts, samples = pool_evidence(evidence)
    if feature in {"gap", "hold"}:
        values = samples[target]
        baseline = [value for key, group in samples.items() if key.startswith(feature + ":")
                    for value in group]
        observation = {"count": len(values), "median_ms": median(values), "typical_ms": median(baseline)}
    else:
        observation = {"count": contexts[focus] if feature == "insert" else n[target], "errors": errors[target]}

    highlights = []
    text = prompt["text"]
    for start in range(len(text)):
        if not text.startswith(focus, start) or (match_kind == "singleton" and not singleton(text, start)):
            continue
        end = start + len(focus)
        if highlights and start < highlights[-1][1]:
            highlights[-1][1] = end
        else:
            highlights.append([start, end])

    words = prompt["practice_words"]
    return {
        "kind": "adaptive", "feature": feature, "focus": focus, "observation": observation,
        "matching_words": round(exposure_share(target, words) * len(words)),
        "practice_words": len(words), "highlights": highlights,
        **({"extra_letter": target.split(":")[1]} if feature == "insert" else {}),
    }


def choose(history, model, avoid="", skipped="", *, demo_evidence=()):
    evidence = recent_evidence(history)
    weaknesses, pace = infer(evidence)
    live_pace = pace
    uses_demo = False
    if not weaknesses and demo_evidence and len(evidence) < HISTORY_LIMIT:
        demo_weaknesses, demo_pace = infer(demo_evidence)
        if demo_weaknesses:
            evidence = demo_evidence
            weaknesses, pace = demo_weaknesses, demo_pace
            uses_demo = True
    recent = [row["issued"] for row in history if row.get("issued")][:RECENT_PROMPTS]
    pool = WordPool(avoid, skipped.split() + [word for prompt in recent for word in prompt["text"].split()])
    recent_words = [word for prompt in recent for word in prompt["practice_words"]]
    best, best_score = None, float("-inf")
    if weaknesses:
        lower = cholesky(model["A"])
        projected_b = forward_solve(lower, model["b"])
        for weakness in weaknesses:
            target = weakness.target
            previous = next((row["adaptive_reward"]["target_gain"] for row in history
                             if row.get("adaptive_reward") and row["issued"].get("target") == target), 0)
            share = exposure_share(target, recent_words)
            kind, key = target.split(":", 1)
            for intensity in (INTENSITIES if model["updates"] else (50, 30, 70)):
                prompt = pool.targeted(target, intensity)
                if prompt is None:
                    continue
                x = [1, weakness.severity, weakness.n / (weakness.n + 12), previous, share, intensity / 100,
                     *(int(kind == feature) for feature in TARGET_LABELS)]
                action_score = score(lower, projected_b, x)
                if best is None or action_score > best_score:
                    best_score = action_score
                    focus = key.split(":")[-1]
                    best = prompt | {"target": target, "intensity": intensity, "x": x,
                                     "reference": weakness.reference,
                                     "reason": f"Adaptive practice · {TARGET_LABELS[kind]} {focus}"}
                if not model["updates"]:
                    break
            if best and not model["updates"]:
                break
    if best is None:
        pace = live_pace
        prompt = pool.general()
        if prompt is None:
            return None
        best = prompt | {"reason": "General practice" if evidence else "Calibration"}
        kind = "constraints" if weaknesses else "general" if evidence else "calibration"
        best["explanation"] = {"kind": kind}
    else:
        best["explanation"] = explain_target(best, evidence)
        if uses_demo:
            best["explanation"]["source"] = "demo"
    best["estimated_seconds"] = round(pace * (len(best["text"]) - 1) / 1000, 1) if pace else None
    return best
