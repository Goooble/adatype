"""Evidence returned alongside live recommendations and suggestions."""
from collections import Counter

from practice import build_profile, is_letter
from typing_model import COMMON_TRANSPOSITIONS, DEMO_LANGUAGE, align



def capitalization_evidence_met(rows):
    """Require repeated evidence across attempts, not several misses within one."""
    return sum(1 for row in rows if (stats := row.get("practice")) and stats["errors"].get("shift", 0)) >= 2


def live_selection_history(rows, strategy):
    """Leave observed evidence intact; withhold weak modifier evidence from live ranking."""
    if strategy != "adaptive" or capitalization_evidence_met(rows):
        return rows
    result = []
    for row in rows:
        stats = row.get("practice")
        if stats and stats["errors"].get("shift", 0):
            errors = dict(stats["errors"])
            del errors["shift"]
            row = row | {"practice": stats | {"errors": errors}}
        result.append(row)
    return result


def exercise_explanation(recommendation, rows, strategy):
    profile = build_profile(rows)
    signals = []
    if profile.attempts >= 3 and strategy != "fixed":
        text = recommendation["text"]
        letters = {key for key in text.lower() if is_letter(key)}
        adjacent = {a + b for a, b in zip(text.lower(), text.lower()[1:]) if is_letter(a) and is_letter(b)}
        features = {key: ("letter", key) for key in letters}
        if strategy == "adaptive":
            features.update({key: ("transition", key) for key in adjacent})
            features.update({f"repeat:{key}": ("repeat", key) for key in letters})
            if any(key.isupper() for key in text):
                features["shift"] = "capital", "capital letters"
        observations, errors = Counter(), Counter()
        for row in rows:
            if stats := row.get("practice"):
                observations.update(stats["exposure"])
                errors.update(stats["errors"])
                for key, (misses, presses) in stats["repeat_keys"].items():
                    observations[f"repeat:{key}"] += presses
                    errors[f"repeat:{key}"] += misses
        ranked = sorted((key for key in features if errors[key]),
                        key=lambda key: (-errors[key], key))
        signals = [
            {"kind": features[key][0], "label": features[key][1],
             "observations": observations[key], "errors": errors[key]}
            for key in ranked[:5]
        ]
    uses_pace_budget = profile.attempts >= 3 and strategy == "adaptive"
    return {
        "strategy": strategy,
        "eligible_attempts": profile.attempts,
        "calibration_attempts": 3,
        "capitalization_evidence_met": capitalization_evidence_met(rows),
        "observed_pace_ms": round(profile.pace, 1) if profile.observed_pace else None,
        "pace_budget_seconds": round(profile.budget / 1000, 1) if uses_pace_budget else None,
        "signals": signals,
    }


def correction_explanation(word, previous, proposal, learned, artifacts):
    replacement = proposal["replacement"].lower()
    observed = word.lower()
    _, alignment = align(replacement, observed)
    edits = {(expected, actual) for expected, actual in alignment if expected != actual}
    kinds = set()
    for expected, actual in edits:
        if not expected:
            kinds.add("extra_letter")
        elif not actual:
            kinds.add("missing_letter")
        elif len(expected) == len(actual) == 2:
            kinds.add("transposition")
        else:
            kinds.add("substitution")
    rule = None
    if proposal["automatic"]:
        common = not word.isupper() and COMMON_TRANSPOSITIONS.get(observed) == replacement
        rule = "common_transposition" if common else "margin_and_uncommon_input"
    context = artifacts.get("language", DEMO_LANGUAGE)
    return {
        "margin": proposal["margin"],
        "minimum_margin": artifacts.get("margin", .18),
        "automatic_rule": rule,
        "personal_edit_observations": sum((learned or {}).get(edit, 0) for edit in edits),
        "preceding_word_pair_count": context[1][previous.lower(), replacement],
        "edit_kinds": sorted(kinds),
        "uses_runtime_priors": bool(artifacts),
    }
