"""Text alignment, online keyboard profiles, correction, and exercise ranking."""
from collections import Counter
from functools import lru_cache
import json
from math import log
from pathlib import Path
from statistics import median
import re

from wordfreq import zipf_frequency

from phrases import PHRASES

ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
POSITIONS = {
    key: (row, col + offset)
    for row, (keys, offset) in enumerate(zip(ROWS, (0, .25, .75)))
    for col, key in enumerate(keys)
}
NEAR = {
    key: tuple(other for other, (y, x) in POSITIONS.items()
               if other != key and abs(y - row) <= 1 and abs(x - col) <= 1.1)
    for key, (row, col) in POSITIONS.items()
}
def language_counts(phrases):
    words, bigrams = Counter(), Counter()
    for phrase in phrases:
        tokens = re.findall("[a-z]+", phrase.lower())
        words.update(tokens)
        bigrams.update(zip(tokens, tokens[1:]))
    return words, bigrams


DEMO_LANGUAGE = language_counts(PHRASES)
COMMON_TRANSPOSITIONS = {"teh": "the", "adn": "and"}


@lru_cache(maxsize=1)
def research_artifacts():
    processed = Path(__file__).resolve().parents[1] / "data" / "processed"
    path = processed / "runtime-priors.json"
    if not path.exists():
        return {}
    content = json.loads(path.read_text())
    if "language" in content:
        words, bigrams = content["language"]
        content["language"] = Counter(words), Counter({(a, b): n for a, b, n in bigrams})
    content["edits"] = Counter({(a, b): n for a, b, n in content.get("edits", [])})
    return content


def edit_cost(expected, observed):
    if expected == observed:
        return 0.0
    if len(expected) == 2 and len(observed) == 2:
        return .85
    if not expected or not observed:
        return 1.0
    return .85 if observed in NEAR.get(expected, ()) else 1.25


def alignment_steps(expected, observed, i, j):
    if i and j:
        yield 1, 1
    if i > 1 and j > 1 and observed[j-2] != observed[j-1] and expected[i-2:i] == observed[j-2:j][::-1]:
        yield 2, 2
    if i:
        yield 1, 0
    if j:
        yield 0, 1


def align(expected, observed, cost=lambda a, b: int(a != b), *, prefix=False):
    """Return the best adjacent-transposition alignment and its total cost."""
    width = len(observed) + 1
    scores = [[0.0] * width for _ in range(len(expected) + 1)]
    steps = [[(0, 0)] * width for _ in scores]
    for i in range(len(scores)):
        for j in range(width):
            if not (i or j):
                continue
            def score(step):
                a, b = step
                return scores[i-a][j-b] + cost(expected[i-a:i], observed[j-b:j])
            a, b = min(alignment_steps(expected, observed, i, j), key=score)
            steps[i][j] = (a, b)
            scores[i][j] = score((a, b))
    i, j = len(expected), len(observed)
    if prefix:
        i = min(range(i + 1), key=lambda end: (scores[end][j], abs(end - j), -end))
    total = scores[i][j]
    edits = []
    while i or j:
        a, b = steps[i][j]
        edits.append((expected[i-a:i], observed[j-b:j]))
        i -= a
        j -= b
    return total, list(reversed(edits))


def metrics(target, text, elapsed_ms, corrections):
    distance, _ = align(target, text)
    return {
        "cer": round(distance / max(1, len(target)), 4),
        "effective_wpm": round(max(0, len(target) - distance) * 12000 / max(1, elapsed_ms), 1),
        "manual_corrections": corrections,
    }


def summarize(target, raw, events):
    _, edits = align(target, raw)
    exposures, errors, substitutions = Counter(), Counter(), Counter()
    previous = ""
    for expected, observed in edits:
        for key in expected:
            exposures[key] += 1
            if previous:
                exposures[previous + key] += 1
            if expected != observed:
                errors[key] += 1
                if previous:
                    errors[previous + key] += 1
            previous = key
        if expected != observed:
            substitutions[(expected, observed)] += 1

    presses, completed = {}, []
    latencies, holds, flights = {}, {}, {}
    sequence = 0
    for event in events:
        kind, key, timestamp = event["kind"], event["key"].lower(), event["ms"]
        if kind == "boundary":
            presses.clear()
            sequence += 1
        elif kind == "down" and key in POSITIONS and not event["repeat"]:
            presses[key] = timestamp
        elif kind == "up" and key in presses:
            start = presses.pop(key)
            hold = timestamp - start
            if 0 <= hold <= 5000:
                completed.append((sequence, start, timestamp, key))
                holds.setdefault(key, []).append(hold)
    completed.sort()
    for (first, start, release, prior), (second, end, _, key) in zip(completed, completed[1:]):
        delay = end - start
        if first == second and 15 <= delay <= 3000:
            pair = prior + key
            latencies.setdefault(pair, []).append(delay)
            flight = end - release
            if -3000 <= flight <= 3000:
                flights.setdefault(pair, []).append(flight)
    return {
        "exposures": dict(exposures), "errors": dict(errors),
        "edits": [[a, b, n] for (a, b), n in substitutions.items()],
        "latencies": {pair: median(values) for pair, values in latencies.items()},
        "holds": {key: median(values) for key, values in holds.items()},
        "flights": {pair: median(values) for pair, values in flights.items()},
    }


@lru_cache(maxsize=32768)
def frequency(word):
    return zipf_frequency(word, "en")


def variants(word):
    alphabet = "".join(ROWS)
    for index, character in enumerate(word):
        yield word[:index] + word[index + 1:]
        for letter in alphabet:
            if letter != character:
                yield word[:index] + letter + word[index + 1:]
        if index + 1 < len(word):
            yield word[:index] + word[index:index + 2][::-1] + word[index + 2:]
    for index in range(len(word) + 1):
        for letter in alphabet:
            yield word[:index] + letter + word[index:]


def correction(word, previous="", learned=None, context=True, language=None, population=None):
    """Suggest a conservative edit using only the observed word and preceding word."""
    if not re.fullmatch("[A-Za-z]{2,24}", word):
        return None
    lower = word.lower()
    learned = learned or Counter()
    population = population or Counter()
    words, bigrams = language if language is not None else DEMO_LANGUAGE
    candidates = {lower}
    candidates.update(candidate for candidate in variants(lower) if frequency(candidate) >= 2.5)
    fragments = {lower[i:i + 2] for i in range(len(lower) - 1)}
    contextual = (candidate for candidate in words
                  if abs(len(candidate) - len(lower)) <= 2
                  and any(fragment in candidate for fragment in fragments))
    candidates.update(sorted(contextual, key=lambda item: (-bigrams[previous.lower(), item],
                                                            -words[item], item))[:16])

    def personalized_cost(expected, observed):
        base = edit_cost(expected, observed)
        pooled = min(.3, .045 * log(1 + population[expected, observed]))
        return base / (1 + pooled + log(1 + learned[expected, observed]) * .35)

    def score(candidate):
        distance = align(candidate, lower, personalized_cost)[0]
        known = frequency(candidate)
        unchanged = 1.8 if candidate == lower and known >= 2.5 else 0
        prior = .25 * log(1 + bigrams[previous.lower(), candidate]) if context else 0
        return .9 * known - 2.45 * distance + unchanged + prior

    scores = sorted(((score(candidate), candidate) for candidate in candidates), reverse=True)
    best, candidate = scores[0]
    if candidate == lower or len(scores) < 2:
        return None
    margin = best - scores[1][0]
    if margin < .18:
        return None
    replacement = candidate.upper() if word.isupper() else candidate.capitalize() if word.istitle() else candidate
    keep_score = next(score for score, word in scores if word == lower)
    alternatives = [
        alternative.upper() if word.isupper() else alternative.capitalize() if word.istitle() else alternative
        for rating, alternative in scores[1:]
        if alternative != lower and rating > keep_score and best - rating < 1.1
    ][:2]
    return {"replacement": replacement, "alternatives": alternatives, "margin": round(margin, 3),
            "automatic": (margin >= 1.1 and frequency(lower) < 2.5)
            or (not word.isupper() and COMMON_TRANSPOSITIONS.get(lower) == candidate)}


def choose_phrase(history, strategy, avoid="", skip=(), priors=None):
    allowed = [(index, phrase) for index, phrase in enumerate(PHRASES)
               if not set(phrase).intersection(avoid)]
    if not allowed:
        return None
    priors = priors or {}
    recent = {row["phrase_id"] for row in history[:4]}
    eligible = [(index, phrase) for index, phrase in allowed if index not in recent and index not in skip]
    eligible = eligible or [(i, p) for i, p in allowed if i not in skip] or allowed
    if strategy == "fixed" or len(history) < 3:
        index, phrase = eligible[0]
        return index, phrase, "Calibration" if len(history) < 3 else "Fixed practice"

    exposures, errors, older_exposures, older_errors = Counter(), Counter(), Counter(), Counter()
    delays = {}
    for index, row in enumerate(history):
        stats = row["stats"]
        exposures.update(stats["exposures"])
        errors.update(stats["errors"])
        if index >= 3:
            older_exposures.update(stats["exposures"])
            older_errors.update(stats["errors"])
        for pair, value in stats["latencies"].items():
            delays.setdefault(pair, []).append(value)

    def score(item):
        _, phrase = item
        keys = [key for key in phrase if key != " "]
        pairs = [a + b for a, b in zip(phrase, phrase[1:]) if a in POSITIONS and b in POSITIONS]
        rate = sum((errors[k] + .5) / (exposures[k] + 5) for k in keys) / len(keys)
        if strategy == "weak":
            return rate
        trend = sum((older_errors[k] + .5) / (older_exposures[k] + 5)
                    - (errors[k] - older_errors[k] + .5) / (exposures[k] - older_exposures[k] + 5)
                    for k in keys) / len(keys)
        latency = sum(max(0, median(delays.get(p, [priors.get("latency", {}).get(p, 150)])) - 150)
                      for p in pairs) / max(1, len(pairs))
        pair_error = sum((errors[p] + 5 * priors.get("error", {}).get(p, .1)) / (exposures[p] + 5)
                         for p in pairs) / max(1, len(pairs))
        return -abs(rate - .14) + .5 * max(0, trend) + min(latency / 5000, .08) + .15 * pair_error

    index, phrase = max(eligible, key=score)
    label = "Weak-key practice" if strategy == "weak" else "Adaptive practice"
    if strategy == "adaptive" and any(errors[key] >= 4 and errors[key] / exposures[key] > .25
                                      for key in set(phrase)):
        label += " · assistance may help"
    return index, phrase, label
