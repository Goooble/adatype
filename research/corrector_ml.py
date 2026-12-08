"""Pretrain, calibrate and evaluate the learned personal corrector on seeded simulated typists.

    PYTHONPATH=backend python research/corrector_ml.py train
    PYTHONPATH=backend python research/corrector_ml.py evaluate
    PYTHONPATH=backend python research/corrector_ml.py personalize

All typists come from backend/simulator.py. Training, development and test typists have disjoint
profile ids and seeds. Results are about simulated typing only; see the notes printed by `evaluate`.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import random
import sys
import time

import numpy as np
from wordfreq import top_n_list, word_frequency

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import learned_corrector as lc  # noqa: E402
from simulator import profiles, simulate  # noqa: E402
from typing_model import align, correction  # noqa: E402

POOL = [w for w in top_n_list("en", 8000) if w.isalpha() and w.isascii() and w.islower() and len(w) >= 2
        and w not in lc.NOT_WORDS]
WEIGHTS = [word_frequency(w, "en") ** .8 for w in POOL]
SPLITS = {"train": (1001, 0, 120, 30), "dev": (2002, 1000, 36, 30), "test": (3003, 2000, 36, 30)}
TEXT_PATTERNS = {"omit", "substitute", "insert", "repeat", "transpose", "mixed"}
MAX_ROWS = 44


def typists(split):
    seed, offset, count, _ = SPLITS[split]
    return profiles(seed, count, offset)


def stream(profile, seed, sentences):
    """(typed word, intended word, previous intended word) triples from simulated sentences."""
    rng = random.Random(seed)
    items = []
    for _ in range(sentences):
        target = " ".join(rng.choices(POOL, WEIGHTS, k=rng.randint(5, 9)))
        typed = simulate(target, profile, rng.randrange(1 << 30))["typed"].lower()
        expected, observed = target.split(" "), typed.split(" ")
        if len(expected) != len(observed):
            continue
        previous = ""
        for got, want in zip(observed, expected):
            if len(got) >= 2 and got.isalpha():
                items.append((got, want, previous))
            previous = want
    return items


def collect(split):
    """Feature rows for every word, with count features evolving as each typist is observed."""
    seed, _, _, sentences = SPLITS[split]
    rows, labels, covered, typo = [], [], [], []
    for profile in typists(split):
        state = lc.new_state()
        for got, want, previous in stream(profile, seed * 7919 + profile.id, sentences):
            base = lc.candidate_set(got, state)
            cands = base if want in base else base + [want]
            rows.append([lc.features(got, previous, c, state) for c in cands][:MAX_ROWS])
            labels.append(min(cands.index(want), MAX_ROWS - 1))
            covered.append(want in base)
            typo.append(got != want)
            lc.observe(state, got, want)
    return rows, np.array(labels), np.array(covered), np.array(typo)


def pad(rows):
    X = np.zeros((len(rows), MAX_ROWS, len(lc.FEATURES)), dtype=np.float32)
    mask = np.zeros((len(rows), MAX_ROWS), dtype=bool)
    for i, row in enumerate(rows):
        X[i, :len(row)] = row
        mask[i, :len(row)] = True
    return X, mask


def probabilities(w, X, mask):
    logits = np.where(mask, X @ w, -1e9)
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits) * mask
    return p / p.sum(axis=1, keepdims=True)


def fit(X, mask, y, epochs=40, rate=.05, l2=1e-4, seed=0):
    rng = np.random.default_rng(seed)
    w = np.zeros(X.shape[2])
    m, v, step = np.zeros_like(w), np.zeros_like(w), 0
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for start in range(0, len(y), 1024):
            batch = order[start:start + 1024]
            p = probabilities(w, X[batch], mask[batch])
            p[np.arange(len(batch)), y[batch]] -= 1
            grad = np.einsum("nm,nmf->f", p, X[batch]) / len(batch) + l2 * w
            step += 1
            m = .9 * m + .1 * grad
            v = .999 * v + .001 * grad ** 2
            w -= rate * (m / (1 - .9 ** step)) / (np.sqrt(v / (1 - .999 ** step)) + 1e-8)
    return w


def calibrate(w, X, mask, y, covered):
    """tau_auto is the lowest probability whose automatic changes are at least 99% correct on dev.
    Words whose intended form was not a generated candidate are scored as the app would see them:
    the appended label row is hidden, so any change to them counts as wrong."""
    mask = mask.copy()
    hidden = ~covered
    mask[np.flatnonzero(hidden), y[hidden]] = False
    p = probabilities(w, X, mask)
    best, prob = p.argmax(axis=1), p.max(axis=1)
    changed = best != 0
    right = best == y
    tau = .99
    for candidate in np.arange(.5, .995, .005):
        sel = changed & (prob >= candidate)
        if sel.sum() >= 50 and right[sel].mean() >= .99:
            tau = float(candidate)
            break
    return round(tau, 3)


def train(args):
    start = time.time()
    data = {split: collect(split) for split in ("train", "dev")}
    print(f"collected in {time.time() - start:.0f}s:",
          {k: (len(v[1]), f"typo rate {v[3].mean():.3f}", f"candidate coverage of typos {v[2][v[3]].mean():.3f}")
           for k, v in data.items()})
    Xtr, mtr = pad(data["train"][0])
    Xdv, mdv = pad(data["dev"][0])
    w = fit(Xtr, mtr, data["train"][1], epochs=args.epochs)
    tau_auto = calibrate(w, Xdv, mdv, data["dev"][1], data["dev"][2])
    nll = lambda X, m, y: float(-np.log(probabilities(w, X, m)[np.arange(len(y)), y] + 1e-12).mean())
    settings = {"features": list(lc.FEATURES), "weights": [round(float(x), 5) for x in w],
                "tau_suggest": .5, "tau_auto": tau_auto, "rate": args.rate, "l2": args.l2,
                "meta": {"train_words": len(data["train"][1]), "dev_words": len(data["dev"][1]),
                         "train_nll": round(nll(Xtr, mtr, data["train"][1]), 4),
                         "dev_nll": round(nll(Xdv, mdv, data["dev"][1]), 4),
                         "seeds": {k: v[0] for k, v in SPLITS.items()},
                         "note": "Trained on seeded simulator typists; thresholds calibrated on dev."}}
    target = ROOT / "backend" / "corrector-priors.json"
    target.write_text(json.dumps(settings, indent=1))
    print("wrote", target, "tau_auto", tau_auto, settings["meta"])
    print(dict(zip(lc.FEATURES, settings["weights"])))


def tally(results):
    """results: list of (typed, intended, proposal or None) -> metric dict."""
    typos = [(g, w, p) for g, w, p in results if g != w]
    clean = [(g, w, p) for g, w, p in results if g == w]
    autos = [(g, w, p) for g, w, p in results if p and p["automatic"]]
    count = lambda rows, test: sum(1 for r in rows if test(r))
    return {
        "typos": len(typos), "clean": len(clean),
        "fixed": count(typos, lambda r: r[2] and r[2]["replacement"].lower() == r[1]) / max(1, len(typos)),
        "wrong_fix": count(typos, lambda r: r[2] and r[2]["replacement"].lower() != r[1]) / max(1, len(typos)),
        "false_change": count(clean, lambda r: r[2]) / max(1, len(clean)),
        "auto_fixed": count(typos, lambda r: r[2] and r[2]["automatic"] and r[2]["replacement"].lower() == r[1]) / max(1, len(typos)),
        "auto_precision": count(autos, lambda r: r[1] != r[0] and r[2]["replacement"].lower() == r[1]) / max(1, len(autos)),
        "auto_false": count(clean, lambda r: r[2] and r[2]["automatic"]) / max(1, len(clean)),
    }


def line(name, m):
    return (f"{name:34} fixed {m['fixed']:.3f}  wrong {m['wrong_fix']:.3f}  false-change {m['false_change']:.4f}"
            f"  | auto: fixed {m['auto_fixed']:.3f} precision {m['auto_precision']:.3f} false {m['auto_false']:.4f}")


def heuristic(word, previous, learned=None):
    return correction(word, previous, learned)


def evaluate(args):
    seed, _, _, sentences = SPLITS["test"]
    rows = []
    for profile in typists("test"):
        for got, want, previous in stream(profile, seed * 7919 + profile.id, sentences):
            rows.append((profile.id, got, want, previous))
    print(f"test words {len(rows)} from {len(typists('test'))} simulated typists")
    ours, base = [], []
    cold = lc.new_state()
    start = time.time()
    for _, got, want, previous in rows:
        ours.append((got, want, lc.propose(got, previous, cold)))
    print(f"learned corrector {1000 * (time.time() - start) / len(rows):.1f} ms/word")
    start = time.time()
    for _, got, want, previous in rows:
        base.append((got, want, heuristic(got, previous)))
    print(f"heuristic corrector {1000 * (time.time() - start) / len(rows):.1f} ms/word")
    print(line("heuristic (current), cold", tally(base)))
    print(line("learned model, cold", tally(ours)))
    users = sorted({r[0] for r in rows})
    rng = random.Random(0)
    gains = []
    for _ in range(500):
        chosen = [rng.choice(users) for _ in users]
        pick = lambda results: [x for u in chosen for x, r in zip(results, rows) if r[0] == u]
        gains.append(tally(pick(ours))["fixed"] - tally(pick(base))["fixed"])
    print(f"fixed-rate gain over heuristic: {np.mean(gains):+.3f}  95% user-bootstrap CI "
          f"[{np.percentile(gains, 2.5):+.3f}, {np.percentile(gains, 97.5):+.3f}]")

    pool = top_n_list("en", 40000)[20000:]
    rare = random.Random(1).sample([w for w in pool if w.isalpha() and w.isascii() and w.islower() and len(w) >= 4], 600)
    print("rare correct words (ranks 20k-40k), share changed: heuristic %.3f  learned %.3f" % (
        np.mean([bool(heuristic(w, "")) for w in rare]), np.mean([bool(lc.propose(w, "", cold)) for w in rare])))

    human = [l.split(">") for l in """recieve>receive definately>definitely seperate>separate occured>occurred
        untill>until wich>which thier>their wierd>weird adress>address begining>beginning beleive>believe
        calender>calendar collegue>colleague comming>coming concious>conscious embarass>embarrass
        enviroment>environment existance>existence foriegn>foreign goverment>government harrass>harass
        immediatly>immediately independant>independent knowlege>knowledge millenium>millennium
        neccessary>necessary noticable>noticeable occassion>occasion posession>possession refered>referred
        relevent>relevant succesful>successful tommorow>tomorrow truely>truly wether>whether
        accomodate>accommodate acheive>achieve agressive>aggressive apparantly>apparently becuase>because
        tounge>tongue teh>the adn>and taht>that jsut>just hte>the restaraunt>restaurant""".split()]
    for name, fn in (("heuristic", lambda w: heuristic(w, "")), ("learned", lambda w: lc.propose(w, "", cold))):
        hits = [fn(g) for g, _ in human]
        right = sum(1 for h, (_, w) in zip(hits, human) if h and h["replacement"] == w)
        wrong = sum(1 for h, (_, w) in zip(hits, human) if h and h["replacement"] != w)
        auto = sum(1 for h, (_, w) in zip(hits, human) if h and h["automatic"] and h["replacement"] == w)
        print(f"{len(human)} common human misspellings, {name}: fixed {right}, wrong {wrong}, auto-fixed {auto}")


def personalize(args):
    """Learning curve: accuracy on fresh text after N labelled words from the same simulated typist."""
    seed, _, _, _ = SPLITS[args.split]
    users = [p for p in typists(args.split) if p.pattern in TEXT_PATTERNS][:args.users]
    levels = [0, 25, 100, 300, 800]
    arms = {"counts + online weights": args.rate, "counts only": 0.0}
    table = {(arm, level): [] for arm in arms for level in levels}
    for profile in users:
        warm = stream(profile, seed * 104729 + profile.id, 130)
        fresh = stream(profile, seed * 15485863 + profile.id, args.eval_sentences)
        for arm, rate in arms.items():
            state = lc.new_state()
            done = 0
            for level in levels:
                for got, want, previous in warm[done:level]:
                    lc.learn(state, got, want, previous, rate=rate)
                done = level
                snapshot = deepcopy(state)
                table[arm, level].append(tally([(g, w, lc.propose(g, p, snapshot)) for g, w, p in fresh]))
    print(f"{len(users)} typists, {args.eval_sentences} fresh sentences each (~{len(fresh)} words)")
    for arm in arms:
        for level in levels:
            cells = table[arm, level]
            avg = {k: float(np.mean([c[k] for c in cells])) for k in cells[0]}
            print(line(f"{arm}, {level} labelled words", avg))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("train", "evaluate", "personalize"))
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--rate", type=float, default=.05)
    parser.add_argument("--l2", type=float, default=.1)
    parser.add_argument("--users", type=int, default=12)
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    parser.add_argument("--eval-sentences", type=int, default=45)
    args = parser.parse_args()
    {"train": train, "evaluate": evaluate, "personalize": personalize}[args.command](args)


if __name__ == "__main__":
    main()
