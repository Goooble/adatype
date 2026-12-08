"""Online-learned personal autocorrect.

Every typed word is scored against a set of candidate replacements, including "keep as typed",
by a conditional-logit (softmax) ranker over a small feature vector. Two things make it personal:

* count features per profile: which keys, edit types and words this user produces, which fixes
  they accepted or rejected, and how often they make errors at all;
* a per-profile weight correction ("delta") updated by one SGD step per labelled word.

Global weights and decision thresholds come from research/corrector_ml.py and live in
corrector-priors.json. Without that file, or with ADATYPE_CORRECTOR=heuristic, ready() is False
and the API falls back to the original heuristic corrector.
"""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
import json
from math import exp, log, log1p
import os
from pathlib import Path
import re

from wordfreq import top_n_list

from typing_model import DEMO_LANGUAGE, NEAR, align, edit_cost, frequency, research_artifacts, variants

PRIORS = Path(__file__).with_name("corrector-priors.json")
VOCAB_SIZE = 60_000
MAX_CANDIDATES = 30
MAX_PERSONAL = 10
DELTA_LIMIT = 2.0
# Net rejections of one exact typo -> replacement pair (rejections minus acceptances). The first one
# stops the change from being applied automatically, the second stops it being offered at all.
# Accepting the fix again moves the count back up. The softmax ranker alone reacts too slowly.
REJECT_NO_AUTO = 1
REJECT_SUPPRESS = 2
STATE_LIMIT = 1500
NOT_WORDS = frozenset("ll ve re don isn didn doesn couldn wouldn shouldn hasn haven wasn weren aren ain".split())
TYPES = ("swap", "near", "far", "omit", "insert", "dup")
FEATURES = ("keep", "zipf", "zipf_gain", "keep_zipf", "cost", *TYPES, "first_miss", "ops",
            "bigram", "habit_key", "habit_type", "known", "fix_history", "error_rate")
WORD = re.compile("[a-z]{2,24}")


@lru_cache(maxsize=1)
def model():
    if os.environ.get("ADATYPE_CORRECTOR") == "heuristic" or not PRIORS.exists():
        return None
    data = json.loads(PRIORS.read_text())
    return data if data.get("features") == list(FEATURES) else None


def ready():
    if os.environ.get("ADATYPE_CORRECTOR") == "heuristic":
        return False
    return model() is not None


@lru_cache(maxsize=1)
def index():
    words = frozenset(word for word in top_n_list("en", VOCAB_SIZE)
                      if re.fullmatch("[a-z]+", word) and (len(word) > 1 or word in "ai")
                      and word not in NOT_WORDS)
    deletes = defaultdict(list)
    for word in words:
        for i in range(len(word)):
            deletes[word[:i] + word[i + 1:]].append(word)
    return words, dict(deletes)


def warm():
    index()
    generated("teh")


@lru_cache(maxsize=100_000)
def edit_profile(candidate, typed):
    """Weighted cost and typed edit operations that turn `candidate` into `typed`."""
    cost, steps = align(candidate, typed, edit_cost)
    ops, seen, position = [], "", 0
    for expected, observed in steps:
        if expected != observed:
            if len(expected) == 2 and len(observed) == 2:
                ops.append(("swap", "swap:" + expected))
            elif not expected:
                doubled = observed == seen[-1:] or observed == candidate[position:position + 1]
                ops.append(("dup", "dup:" + observed) if doubled else ("insert", "ins:" + observed))
            elif not observed:
                ops.append(("omit", "omit:" + expected))
            else:
                near = len(expected) == 1 and len(observed) == 1 and observed in NEAR.get(expected, ())
                ops.append(("near" if near else "far", f"sub:{expected}>{observed}"))
        seen += observed
        position += len(expected)
    return cost, tuple(ops)


@lru_cache(maxsize=50_000)
def generated(typed):
    """Dictionary words within about two edits: any single edit, up to two extra letters,
    or one edit plus one missing letter."""
    words, deletes = index()
    singles = set(variants(typed))
    found = singles & words
    for i in range(len(typed)):
        once = typed[:i] + typed[i + 1:]
        if once in words:
            found.add(once)
        for j in range(len(once)):
            twice = once[:j] + once[j + 1:]
            if twice in words:
                found.add(twice)
    for single in singles:
        found.update(deletes.get(single, ()))
    found.discard(typed)
    shortlist = sorted(found, key=lambda word: -frequency(word))[:80]
    ranked = sorted(shortlist, key=lambda word: (edit_profile(word, typed)[0], -frequency(word)))
    return tuple(ranked[:MAX_CANDIDATES])


def new_state():
    return {"version": 1, "delta": [0.0] * len(FEATURES), "habit": {}, "types": {}, "known": {},
            "fixes": {}, "words": 0, "errors": 0, "updates": 0}


def candidate_set(typed, state, extra=None):
    """The typed word first, then dictionary candidates, then this person's own words."""
    candidates = [typed, *generated(typed)]
    seen = set(candidates)
    personal = [word for word, count in state["fixes"].get(typed, {}).items() if count > 0]
    personal += [word for word in state["known"]
                 if abs(len(word) - len(typed)) <= 2 and (word[0] == typed[0] or word[-1] == typed[-1])
                 and word not in seen and len(edit_profile(word, typed)[1]) <= 2]
    for word in personal[:MAX_PERSONAL]:
        if word not in seen:
            candidates.append(word)
            seen.add(word)
    if extra and extra not in seen:
        candidates.append(extra)
    return candidates


def features(typed, previous, candidate, state):
    keep = candidate == typed
    typed_zipf, zipf = frequency(typed), frequency(candidate)
    cost, ops = (0.0, ()) if keep else edit_profile(candidate, typed)
    kinds = Counter(kind for kind, _ in ops)
    habit, types = state["habit"], state["types"]
    total = sum(types.values())
    words, bigrams = research_artifacts().get("language") or DEMO_LANGUAGE
    del words
    net = state["fixes"].get(typed, {}).get(candidate, 0)
    return [
        float(keep),
        min(zipf, 7) / 7,
        max(-1.5, min(1.5, (zipf - typed_zipf) / 4)),
        keep * min(typed_zipf, 7) / 7,
        cost / 2,
        *(float(kinds[kind]) for kind in TYPES),
        float(not keep and typed[:1] != candidate[:1]),
        len(ops) / 2,
        log1p(bigrams[previous, candidate]) / 3 if previous else 0.0,
        sum(log1p(habit.get(key, 0)) for _, key in ops) / 3,
        sum(log((types.get(kind, 0) + 1) / (total + 6)) for kind, _ in ops) / 3,
        log1p(min(state["known"].get(candidate, 0), 10)) / 3,
        (1 if net >= 0 else -1) * log1p(min(abs(net), 10)) / 3,
        0.0 if keep else log((state["errors"] + 1) / (state["words"] + 2)) / 3,
    ]


def softmax(logits):
    top = max(logits)
    exps = [exp(value - top) for value in logits]
    total = sum(exps)
    return [value / total for value in exps]


def rank(typed, previous, state, candidates, weights=None):
    base = weights if weights is not None else model()["weights"]
    rows = [features(typed, previous, candidate, state) for candidate in candidates]
    logits = [sum((a + b) * x for a, b, x in zip(base, state["delta"], row)) for row in rows]
    return rows, softmax(logits)


def restore_case(word, replacement):
    return replacement.upper() if word.isupper() else replacement.capitalize() if word.istitle() else replacement


def propose(word, previous="", state=None):
    """A correction proposal for the completed `word`, or None to leave it alone."""
    if not re.fullmatch("[A-Za-z]{2,24}", word) or model() is None:
        return None
    typed, before = word.lower(), previous.lower()
    state = state or new_state()
    candidates = candidate_set(typed, state)
    _, probs = rank(typed, before, state, candidates)
    order = sorted(range(len(candidates)), key=lambda i: -probs[i])
    best = order[0]
    settings = model()
    if best == 0 or probs[best] < settings["tau_suggest"]:
        return None
    net = state["fixes"].get(typed, {}).get(candidates[best], 0)
    if net <= -REJECT_SUPPRESS:
        return None
    # Keep alternatives that beat the typed word and are close to the leading correction.
    alternatives = [
        restore_case(word, candidates[index]) for index in order[1:]
        if index != 0 and probs[index] > probs[0] and probs[index] >= probs[best] / 3
        and state["fixes"].get(typed, {}).get(candidates[index], 0) > -REJECT_SUPPRESS
    ][:2]
    return {"replacement": restore_case(word, candidates[best]), "alternatives": alternatives,
            "margin": round(probs[best] - probs[order[1]], 3),
            "automatic": probs[best] >= settings["tau_auto"] and net > -REJECT_NO_AUTO,
            "probability": round(probs[best], 3)}


def observe(state, typed, intended, rejected=None):
    """Update the count features after seeing that `typed` was meant to be `intended`."""
    state["words"] += 1
    state["updates"] += 1
    state["known"][intended] = state["known"].get(intended, 0) + 1
    if typed != intended:
        state["errors"] += 1
        for kind, key in edit_profile(intended, typed)[1]:
            state["habit"][key] = state["habit"].get(key, 0) + 1
            state["types"][kind] = state["types"].get(kind, 0) + 1
        fixes = state["fixes"].setdefault(typed, {})
        fixes[intended] = fixes.get(intended, 0) + 1
    if rejected:
        fixes = state["fixes"].setdefault(typed, {})
        fixes[rejected] = fixes.get(rejected, 0) - 1
    trim(state)


def trim(state):
    if len(state["known"]) > STATE_LIMIT:
        keep = sorted(state["known"].items(), key=lambda item: -item[1])[:STATE_LIMIT * 2 // 3]
        state["known"] = dict(keep)
    if len(state["fixes"]) > STATE_LIMIT:
        keep = sorted(state["fixes"].items(), key=lambda item: -sum(abs(v) for v in item[1].values()))
        state["fixes"] = dict(keep[:STATE_LIMIT * 2 // 3])


def learn(state, typed, intended, previous="", *, rejected=None, weight=1.0, rate=None):
    """One online step: the person typed `typed` and meant `intended`."""
    typed, intended, previous = typed.lower(), intended.lower(), previous.lower()
    if not WORD.fullmatch(typed) or not re.fullmatch("[a-z]{1,24}", intended):
        return
    settings = model()
    step = (settings["rate"] if rate is None else rate) if settings else 0.0
    if step:
        candidates = candidate_set(typed, state, extra=intended)
        rows, probs = rank(typed, previous, state, candidates)
        target = candidates.index(intended)
        for k in range(len(FEATURES)):
            gradient = sum((probs[i] - (i == target)) * rows[i][k] for i in range(len(rows)))
            value = state["delta"][k] - step * weight * (gradient + settings["l2"] * state["delta"][k])
            state["delta"][k] = max(-DELTA_LIMIT, min(DELTA_LIMIT, value))
    observe(state, typed, intended, rejected)


def word_pairs(target, raw):
    """(typed, intended, previous intended) for words that line up between target and raw text."""
    expected = re.findall("[a-z]+", target.lower())
    observed = re.findall("[a-z]+", raw.lower())
    pairs = []
    for tag, a, b, c, d in SequenceMatcher(None, expected, observed, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and b - a == d - c):
            pairs += [(observed[c + i], expected[a + i], expected[a + i - 1] if a + i else "")
                      for i in range(b - a)]
    return pairs


def learn_from_attempt(state, target, raw):
    for typed, intended, previous in word_pairs(target, raw):
        learn(state, typed, intended, previous)


def summary(state):
    habits = sorted(state["habit"].items(), key=lambda item: -item[1])[:5]
    return {"ready": ready(), "words": state["words"], "errors": state["errors"],
            "error_rate": round(state["errors"] / state["words"], 3) if state["words"] else None,
            "habits": [{"pattern": key, "count": count} for key, count in habits],
            "personal_words": len(state["known"]), "updates": state["updates"]}


def load_state(connection, profile_id):
    row = connection.execute("SELECT payload FROM corrector_profiles WHERE profile_id = ?",
                             (profile_id,)).fetchone()
    state = json.loads(row["payload"]) if row else new_state()
    return state if len(state.get("delta", ())) == len(FEATURES) else new_state()


def save_state(connection, profile_id, state):
    connection.execute(
        "INSERT INTO corrector_profiles VALUES (?, ?) ON CONFLICT(profile_id) DO UPDATE SET payload = excluded.payload",
        (profile_id, json.dumps(state)))
