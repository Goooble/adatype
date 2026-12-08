"""Deterministic word assembly for live practice."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import islice
import re

from wordfreq import iter_wordlist

INTENSITIES = (30, 50, 70)
PRACTICE_SIZE = 10
VOCABULARY_SIZE = 10_000
# Wordfreq 3.1.1, English large list. See the source and filtering in README.
VOCABULARY_SHA256 = "dd68b26ecf77b0824e5c87f4d31a24d8baa43e96b776912d70c023fd947e58fb"

# Frozen corpus-derived fallback prompts. Keep the same IDs in the frontend so
# a client can submit a cached attempt after reconnecting.
OFFLINE_PROMPTS = {
    100: "because think from would very just up get the to",
    101: "should after being my which have like people and of",
    102: "through something back world for you over in is part",
}


@lru_cache(maxsize=1)
def vocabulary():
    candidates = (word for word in iter_wordlist("en", "large") if re.fullmatch(r"[a-z]{2,12}", word))
    words = tuple(islice(candidates, VOCABULARY_SIZE))
    fingerprint = sha256(("\n".join(words) + "\n").encode("ascii")).hexdigest()
    if fingerprint != VOCABULARY_SHA256:
        raise RuntimeError("The practice vocabulary does not match the verified Wordfreq release")
    index = defaultdict(list)
    for word in words:
        letters = Counter(word)
        pairs = Counter(a + b for a, b in zip(word, word[1:]))
        singletons = Counter(key for i, key in enumerate(word)
                             if word[i-1:i] != key and word[i+1:i+2] != key)
        doubles = Counter({pair[0]: n for pair, n in pairs.items() if pair[0] == pair[1]})
        for kind, counts in (("letter", letters), ("pair", pairs), ("singleton", singletons), ("double", doubles)):
            for key, n in counts.items():
                index[kind, key].append((word, n))
    return words, dict(index)


def word_feature(target):
    kind, key = target.split(":", 1)
    if kind == "insert":
        return "pair", key.split(":")[1]
    if kind == "gap":
        return "pair", key
    if kind == "repeat":
        return "singleton", key
    return "letter", key


class WordPool:
    def __init__(self, avoid, recent):
        words, self.index = vocabulary()
        excluded = set(avoid)
        self.allowed = tuple(word for word in words if excluded.isdisjoint(word))
        self.recent = set(recent)
        self.rank = {word: i for i, word in enumerate(self.allowed)}
        self.allowed = tuple(sorted(self.allowed, key=self.order))

    def order(self, word):
        return word in self.recent, self.rank[word], word

    def targeted(self, target, intensity):
        matches = {word: count for word, count in self.index.get(word_feature(target), ())
                   if word in self.rank}
        target_count = intensity * PRACTICE_SIZE // 100
        if len(matches) < target_count or len(self.allowed) - len(matches) < PRACTICE_SIZE - target_count:
            return None

        # Prefer two distinct matching words. One word with two exposures and a
        # filler also works when the target is less common.
        matching = sorted(matches, key=self.order)
        filler = [word for word in self.allowed if word not in matches]
        probes = matching[:2]
        double = next((word for word in matching if matches[word] >= 2), None)
        if double is not None:
            alternative = sorted([double, filler[0]], key=self.order)
            if tuple(map(self.order, alternative)) < tuple(map(self.order, probes)):
                probes = alternative
        # Keep the assessment words out of the practice block when the pool
        # has enough alternatives for the requested dose.
        focused = iter(sorted(matching, key=lambda word: word in probes))
        ordinary = iter(sorted(filler, key=lambda word: word in probes))
        practice = [next(focused) if (i + 1) * target_count // PRACTICE_SIZE > i * target_count // PRACTICE_SIZE
                    else next(ordinary) for i in range(PRACTICE_SIZE)]
        probe = " ".join(probes)
        block = " ".join(practice)
        text = " ".join((probe, block, probe))
        return {"text": text, "practice_words": practice,
                "spans": [[0, len(probe)], [len(probe) + len(block) + 2, len(text)]]}

    def general(self):
        available = list(self.allowed)
        if not available:
            return None
        words, covered = [], set()
        # Favour broad letter coverage within a common-word shortlist.
        while available and len(words) < PRACTICE_SIZE:
            word = min(available[:120], key=lambda word: (word in self.recent,
                       -len(set(word) - covered), self.rank[word], word))
            words.append(word)
            covered.update(word)
            available.remove(word)
        return {"text": " ".join(words), "practice_words": words, "spans": []}
