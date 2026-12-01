"""Final-text difficulty labels and independently verified timing features."""
from bisect import bisect_right

from typing_model import POSITIONS, align

from audit_aalto import BACKSPACE


def final_positions(target, typed):
    """Map every target position and attribute alphabetic insertions to a neighboring letter."""
    _, steps = align(target, typed)
    positions, insertions = [], []
    index = 0
    for expected, observed in steps:
        if not expected:
            if any(key in POSITIONS for key in observed):
                insertions.append(len(positions))
        for offset, key in enumerate(expected):
            positions.append({
                "key": key, "error": expected != observed,
                "observed_index": index + offset if expected == observed else None,
            })
        index += len(observed)
    for boundary in insertions:
        candidates = [j for j in (boundary, boundary - 1)
                      if 0 <= j < len(positions) and positions[j]["key"] in POSITIONS]
        if candidates:
            positions[candidates[0]]["error"] = True
    return positions


def timing_positions(events):
    """Keep a mapping from normalized transcript positions to surviving presses."""
    normalized = []
    for key, press, release in events or ():
        if key.isspace():
            if normalized and normalized[-1][0] != " ":
                normalized.append((" ", press, release))
        else:
            normalized.extend((char, press, release) for char in key.lower())
    if normalized and normalized[-1][0] == " ":
        normalized.pop()
    return normalized


def final_observations(row, audit=None):
    positions = final_positions(row["target"], row["typed"])
    events = timing_positions(audit["surviving_events"] if audit else None)
    if "".join(key for key, _, _ in events) != row["typed"]:
        events = []
    backspaces = sorted(press for key, press, _ in audit["events"] if key in BACKSPACE) if events else []
    for index, item in enumerate(positions):
        previous = positions[index - 1]["key"] if index else ""
        previous_index = positions[index - 1]["observed_index"] if index else None
        matched = item["observed_index"]
        hold = latency = None
        if events and item["key"] in POSITIONS and matched is not None:
            _, press, release = events[matched]
            if 0 <= release - press <= 5000:
                hold = release - press
            if previous in POSITIONS and previous_index == matched - 1:
                prior_press = events[previous_index][1]
                delay = press - prior_press
                if 15 <= delay <= 3000 and bisect_right(backspaces, prior_press) == bisect_right(backspaces, press):
                    latency = delay
        yield {"key": item["key"], "previous": previous, "error": item["error"],
               "hold": hold, "latency": latency}
