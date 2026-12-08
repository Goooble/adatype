"""Conservative release-to-press calibration from consented practice attempts."""
from collections import Counter
from dataclasses import dataclass
import json
from math import floor
import os

from bounce_model import fit_thresholds
from typing_model import alignment_steps


def setting(name, default, minimum=0, maximum=100_000):
    try:
        return max(minimum, min(maximum, int(os.getenv("ADATYPE_BOUNCE_" + name, default))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Gate:
    total: int
    each_label: int
    attempts: int

    def met(self, counts, attempts):
        return attempts >= self.attempts and counts.total() >= self.total and all(
            counts[label] >= self.each_label for label in ("intentional", "accidental")
        )


def config():
    cap = setting("MAX_MS", 250, 1, 1000)
    return (
        setting("DEFAULT_MS", 33, maximum=cap), cap, setting("INTENTIONAL_COST", 3, 1),
        Gate(setting("TRAIN_TOTAL", 20, 2), setting("TRAIN_EACH", 5, 1), setting("TRAIN_ATTEMPTS", 3, 2)),
        Gate(setting("VALIDATE_TOTAL", 10, 2), setting("VALIDATE_EACH", 3, 1),
             setting("VALIDATE_ATTEMPTS", 2, 1)),
        setting("MIN_IMPROVEMENT", 2, 1),
    )


def repeat_gaps(events):
    """Yield matches for consecutive physical strokes, irrespective of suppression."""
    code = None
    down = released = prior_index = None
    for index, event in enumerate(events):
        kind, key = event["kind"], event["key"]
        stamp, physical = event["ms"], event.get("code")
        if kind == "boundary":
            code = down = released = prior_index = None
        elif kind == "up" and code is not None and physical == code:
            if released is None and stamp >= down:
                released = stamp
            else:
                code = down = released = prior_index = None
        elif kind == "down" and not event.get("repeat"):
            if event.get("eligible") and physical:
                if code == physical and released is not None and stamp >= released:
                    yield index, prior_index, stamp - released
                if code == physical and (released is None or stamp < released):
                    code = down = released = prior_index = None
                else:
                    code, down, released, prior_index = physical, stamp, None, index
            elif key != "Shift":
                code = down = released = prior_index = None


def exact_matches(target, observed, *, prefix):
    """A character maps to a target position only if all optimal paths agree."""
    width = len(observed) + 1
    costs = [[0] * width for _ in range(len(target) + 1)]
    predecessors = [[[] for _ in range(width)] for _ in costs]
    for i, row in enumerate(costs):
        for j in range(width):
            if not (i or j):
                continue
            choices = [(costs[i-a][j-b] + (target[i-a:i] != observed[j-b:j]), a, b)
                       for a, b in alignment_steps(target, observed, i, j)]
            row[j] = best = min(choice[0] for choice in choices)
            predecessors[i][j] = [(a, b) for cost, a, b in choices if cost == best]

    if prefix:
        best = min(row[-1] for row in costs)
        stack = [(i, width - 1) for i, row in enumerate(costs) if row[-1] == best]
    else:
        stack = [(len(target), width - 1)]
    visited = set()
    mappings = [set() for _ in observed]
    while stack:
        i, j = stack.pop()
        if (i, j) in visited:
            continue
        visited.add((i, j))
        for a, b in predecessors[i][j]:
            if (a, b) == (1, 1) and target[i-1] == observed[j-1]:
                mappings[j-1].add(i-1)
            else:
                for position in range(j-b, j):
                    mappings[position].add(None)
            stack.append((i-a, j-b))
    return {j: next(iter(positions)) for j, positions in enumerate(mappings)
            if len(positions) == 1 and None not in positions}


def physical_text(events, *, replay=None):
    """Keep suppressed glyphs in the physical text and follow direct tail repairs."""
    tokens, shown, erased = [], [], set()
    pending = None
    displayed = ""
    for index, event in enumerate(events):
        kind, name = event["kind"], event["key"]
        if len(tokens) >= 480:
            return tokens, erased, True
        if kind == "boundary":
            pending = None
        elif kind == "down" and event.get("eligible"):
            if not event.get("at_end"):
                return tokens, erased, True
            pending = None
            if event.get("decision") == "bounce":
                tokens.append((index, name))
            elif event.get("decision") != "held":
                pending = (index, name, event.get("repeat", False))
        elif kind == "down" and name != "Shift":
            pending = None
        elif kind == "edit":
            edit = event["edit"]
            start, removed, inserted = edit["start"], edit["removed"], edit["inserted"]
            end = start + len(removed)
            if end > len(shown) or displayed[start:end] != removed:
                return tokens, erased, True
            displayed = displayed[:start] + inserted + displayed[end:]
            if edit["after"] != displayed:
                return tokens, erased, True
            if name == "correction":
                if replay is not None:
                    replay["corrections"][index] = tuple(token for token in shown[start:end] if token is not None)
                shown[start:end] = [None] * len(inserted)
            elif name == "insertText" and not removed and start == len(shown):
                if pending and inserted == pending[1]:
                    index, glyph, repeat = pending
                    if not repeat or replay is not None:
                        tokens.append((index, glyph))
                        shown.append(index)
                    else:
                        shown.append(None)
                else:
                    return tokens, erased, True
            elif name == "deleteContentBackward" and not inserted and end == len(shown) and len(removed) == 1:
                token = shown.pop()
                if token is not None:
                    erased.add(token)
                    if replay is not None:
                        replay["erased_at"][token] = index
            else:
                return tokens, erased, True
            pending = None
    return tokens, erased, False


def redundant_runs(target, survivors, matches, events, partial):
    """Find runs with one intended glyph and unambiguous surrounding anchors."""
    redundant = set()
    start = 0
    while start < len(survivors):
        index, glyph = survivors[start]
        code = events[index]["code"]
        end = start + 1
        while end < len(survivors) and survivors[end][1] == glyph:
            end += 1
        before = matches.get(start - 1, -1 if start == 0 else None)
        after = matches.get(end, len(target) if end == len(survivors) and not partial else None)
        # Which identical contact aligned is immaterial when every path assigns
        # exactly one glyph to the run. Its follow-up intervals are redundant.
        if end > start + 1 and before is not None and after is not None and target[before+1:after] == glyph:
            if all(events[stroke]["code"] == code for stroke, _ in survivors[start:end]):
                redundant.update(stroke for stroke, _ in survivors[start+1:end])
        start = end
    return redundant


def observations(target, events, truncated=False):
    if truncated or any(event["kind"] == "boundary" and event["key"] in {"paste", "composition"}
                        for event in events):
        return []
    tokens, erased, partial = physical_text(events)
    survivors = [(index, glyph) for index, glyph in tokens if index not in erased]
    observed = "".join(glyph for _, glyph in survivors)
    last_word = target.split()[-1]
    partial = partial or not (observed == last_word or observed.endswith(" " + last_word))
    matches = exact_matches(target, observed, prefix=partial)
    redundant = redundant_runs(target, survivors, matches, events, partial)
    survivor_position = {index: position for position, (index, _) in enumerate(survivors)}
    # Map gaps back to strokes by physical code and release timing. Finishing while
    # the final key is still down is fine: the preceding stroke must have released.
    token_position = {index: position for position, (index, _) in enumerate(tokens)}
    result = []
    for index, prior, gap in repeat_gaps(events):
        key = events[index]["code"]
        cursor = token_position.get(index)
        if not cursor or tokens[cursor-1][0] != prior or tokens[cursor-1][1] != tokens[cursor][1]:
            continue
        if index in erased:
            # A direct Backspace identifies the extra physical glyph in a run.
            # Require an aligned surviving anchor and no intended copy missing after it.
            glyph = tokens[cursor][1]
            anchor = cursor - 1
            while anchor >= 0 and tokens[anchor][1] == glyph and tokens[anchor][0] in erased:
                anchor -= 1
            if anchor < 0 or tokens[anchor][1] != glyph:
                continue
            position = survivor_position[tokens[anchor][0]]
            expected = matches.get(position)
            if expected is None:
                continue
            following = expected + 1
            if following < len(target):
                if matches.get(position + 1) != following or target[following] == glyph:
                    continue
            elif partial or position + 1 != len(survivors):
                continue
            label = "accidental"
        elif prior not in erased and index in redundant:
            label = "accidental"
        elif prior not in erased:
            position = survivor_position[index]
            expected = matches.get(position)
            if expected is None or matches.get(position - 1) != expected - 1:
                continue
            # The final run of an unfinished phrase can still be in progress.
            if partial and observed.rfind(" ") < position:
                continue
            label = "intentional"
        else:
            continue
        result.append({"key": key, "repeat_interval_ms": gap, "label": label, "event": index})
    return result


def counts_at(observations, threshold):
    false_positives = sum(row["label"] == "intentional" and row["repeat_interval_ms"] < threshold
                          for row in observations)
    false_negatives = sum(row["label"] == "accidental" and row["repeat_interval_ms"] >= threshold
                          for row in observations)
    return false_positives, false_negatives


def optimum(observations, cap, penalty):
    # Each integer boundary changes the result only when it first exceeds an observed gap.
    changes = Counter()
    loss = 0
    for row in observations:
        accidental = row["label"] == "accidental"
        loss += accidental
        boundary = floor(row["repeat_interval_ms"]) + 1
        if boundary <= cap:
            changes[boundary] += -1 if accidental else penalty
    best = (loss, 0)
    for threshold, change in sorted(changes.items()):
        loss += change
        best = min(best, (loss, threshold))
    return best[1]


def blocks(attempts, train_gate, validation_gate, checked):
    train, counts = [], Counter()
    training_attempts = 0
    for index, (_, rows) in enumerate(attempts):
        train.extend(rows)
        counts.update(row["label"] for row in rows)
        training_attempts += bool(rows)
        if train_gate.met(counts, training_attempts) and (
            index + 1 == len(attempts) or attempts[index+1][0] > checked
        ):
            break
    else:
        return None

    validation, counts = [], Counter()
    validation_attempts = 0
    for number, rows in attempts[index+1:]:
        if number <= checked or not rows:
            continue
        validation.extend(rows)
        counts.update(row["label"] for row in rows)
        validation_attempts += 1
    if validation_gate.met(counts, validation_attempts):
        return train, validation, attempts[-1][0]
    return None


def calibrate(state, attempts, settings=None):
    """Historical threshold search used by the frozen replay scripts."""
    default, cap, penalty, train_gate, validation_gate, improvement = settings or config()
    changed, evaluated = False, False

    def check(scope, current, fallback, samples):
        nonlocal evaluated
        split = blocks(samples, train_gate, validation_gate, state["checked"].get(scope, 0))
        if split is None:
            return current
        train, validation, cursor = split
        state["checked"][scope] = cursor
        evaluated = True
        candidate = optimum(train, cap, penalty)
        if fallback is not None and candidate == fallback:
            references = (current,)
        elif fallback is not None:
            references = (current, fallback)
        else:
            references = (current,)
        fp, fn = counts_at(validation, candidate)
        if fp:
            return current
        for reference in references:
            old_fp, old_fn = counts_at(validation, reference)
            if old_fp * penalty + old_fn - fn < improvement:
                return current
        return candidate

    personal = state["personal_ms"]
    global_ms = default if personal is None else personal
    value = check("global", global_ms, None, attempts)
    if value != global_ms:
        state["personal_ms"] = value
        changed = True

    if state["personal_ms"] is not None:
        fallback = state["personal_ms"]
        keys = state["keys"]
        by_key = {}
        for number, rows in attempts:
            grouped = {}
            for row in rows:
                grouped.setdefault(row["key"], []).append(row)
            for key, group in grouped.items():
                by_key.setdefault(key, []).append((number, group))
        for key, samples in by_key.items():
            current = keys.get(key, fallback)
            value = check(key, current, fallback, samples)
            if value != current:
                changed = True
                if value == fallback:
                    keys.pop(key, None)
                else:
                    keys[key] = value

    if evaluated:
        state["checks"] += 1
    state["recent"] = "updated" if changed else "kept" if evaluated else "collecting"


def calibrate_after_attempt(state, attempts, settings=None):
    """Update the shared profile and per-key estimates from recorded practice."""
    default, cap, penalty, *_ = settings or config()
    samples = [row for _, rows in attempts for row in rows]
    checked = state["checked"].get("logistic")
    if not samples or checked == attempts[-1][0]:
        state["recent"] = "kept" if checked is not None else "collecting"
        return

    def guarded_threshold(rows, candidate, fallback):
        intentional = [row["repeat_interval_ms"] for row in rows if row["label"] == "intentional"]
        if not intentional or not any(row["label"] == "accidental" for row in rows):
            return fallback
        # A learned threshold must leave all observed intentional presses intact.
        candidate = min(candidate, floor(min(intentional)))
        fp, missed = counts_at(rows, fallback)
        _, candidate_missed = counts_at(rows, candidate)
        return candidate if candidate_missed < penalty * fp + missed else fallback

    if len({row["label"] for row in samples}) < 2:
        state["recent"] = "collecting"
        return
    fitted_global, fitted_keys = fit_thresholds(samples, default, cap, penalty)
    global_ms = guarded_threshold(samples, fitted_global, default)
    by_key = {}
    for row in samples:
        by_key.setdefault(row["key"], []).append(row)
    overrides = {}
    for key, rows in by_key.items():
        threshold = guarded_threshold(rows, fitted_keys[key], global_ms)
        if threshold != global_ms:
            overrides[key] = threshold

    personal_ms = global_ms if global_ms != default else None
    changed = personal_ms != state["personal_ms"] or overrides != state["keys"]
    state["personal_ms"] = personal_ms
    state["keys"] = overrides
    state["checked"]["logistic"] = attempts[-1][0]
    state["checks"] += 1
    state["recent"] = "updated" if changed else "kept"


def new_state():
    return {
        "enabled": False, "personal_ms": None, "keys": {}, "checked": {}, "checks": 0,
        "intentional": 0, "accidental": 0, "filtered": 0, "likely_accidental_filtered": 0,
        "recent": "collecting", "generation": 0, "settings_version": 2,
    }


def load_state(connection, profile):
    row = connection.execute("SELECT payload FROM bounce_profiles WHERE profile_id = ?", (profile,)).fetchone()
    if row is None:
        return new_state()
    state = json.loads(row["payload"])
    if "settings_version" not in state:
        # Previously the global fallback was zero even with the toggle on.
        # Preserve active personal filters without silently turning on the new default for others.
        state["enabled"] = state["enabled"] and (state["personal_ms"] is not None or bool(state["keys"]))
        state["settings_version"] = 2
    return state


def save_state(connection, profile, state):
    connection.execute(
        "INSERT INTO bounce_profiles VALUES (?, ?) ON CONFLICT(profile_id) DO UPDATE SET payload = excluded.payload",
        (profile, json.dumps(state)),
    )


def snapshot(state):
    public = {key: value for key, value in state.items() if key not in {"checked", "settings_version"}}
    return public | {"default_ms": config()[0]}


def check_profile(connection, profile, state):
    rows = connection.execute(
        """SELECT rowid, observations FROM bounce_attempts
           WHERE profile_id = ? AND observations != '[]' ORDER BY rowid""",
        (profile,),
    )
    calibrate_after_attempt(state, [(row["rowid"], json.loads(row["observations"])) for row in rows])
    save_state(connection, profile, state)


def record_attempt(connection, profile, attempt_id, phrase_id, target, trace):
    state = load_state(connection, profile)
    if trace["generation"] != state.get("generation", 0):
        return snapshot(state)
    events = trace["events"]
    labels = observations(target, events, trace["truncated"])
    for label in labels:
        label.update(exercise_id=phrase_id, attempt_id=attempt_id, session_id=trace["session_id"])
    connection.execute("INSERT INTO bounce_attempts VALUES (?, ?, ?, ?)", (
        profile, attempt_id, json.dumps({"target": target, **trace}), json.dumps(labels),
    ))
    counts = Counter(row["label"] for row in labels)
    for label in ("intentional", "accidental"):
        state[label] += counts[label]
    state["filtered"] += sum(event.get("decision") == "bounce" for event in events)
    state["likely_accidental_filtered"] += sum(
        row["label"] == "accidental" and events[row["event"]].get("decision") == "bounce" for row in labels
    )
    check_profile(connection, profile, state)
    return snapshot(state)
