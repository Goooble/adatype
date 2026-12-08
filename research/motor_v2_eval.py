"""Replay fixed decisions with production assistance and independently score them."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import pairwise
import json
from pathlib import Path
import re
from statistics import mean
import subprocess

from bounce import blocks, calibrate, config, new_state, observations, repeat_gaps
from practice import build_profile, practice_stats, recommend
from typing_model import align, correction, research_artifacts
from week78_evaluation import dictionary

WORD = re.compile(r"[A-Za-z]{2,24}")
LAST_WORD = re.compile(r"(?:^|[^A-Za-z])([A-Za-z]{2,24})$")
PHYSICAL = dict(zip(" `-=[]\\;',./", (
    "Space", "Backquote", "Minus", "Equal", "BracketLeft", "BracketRight",
    "Backslash", "Semicolon", "Quote", "Comma", "Period", "Slash",
)))
PHYSICAL.update({shifted: PHYSICAL[regular] for shifted, regular in zip("~_+{}|:\"<>?", "`-=[]\\;',./")})


def code_for(key):
    if key.isascii() and key.isalpha() and len(key) == 1:
        return "Key" + key.upper()
    if key in "0123456789" and len(key) == 1:
        return "Digit" + key
    if key and key in ")!@#$%^&*(":
        return "Digit" + str(")!@#$%^&*(".index(key))
    return PHYSICAL.get(key)


def physical_events(row):
    """Strip research annotations and infer US key codes only for proxy replay."""
    return [
        {"kind": event["kind"], "ms": event["ms"], "key": event["key"],
         "code": event.get("code") or code_for(event["key"]), "repeat": bool(event.get("repeat")),
         "eligible": event["kind"] == "down" and code_for(event["key"]) is not None,
         "at_end": True}
        for event in row["events"]
    ]


class BrowserBounce:
    def __enter__(self):
        script = Path(__file__).with_name("motor_v2_bounce.mjs")
        self.process = subprocess.Popen(
            ["node", str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        return self

    def run(self, events, policies):
        line = json.dumps({"events": events, "policies": policies}, allow_nan=False)
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        output = self.process.stdout.readline()
        if not output:
            raise RuntimeError("The production BounceFilter harness stopped responding")
        return [set(indices) for indices in json.loads(output)]

    def __exit__(self, *exception):
        self.process.stdin.close()
        self.process.stdout.close()
        status = self.process.wait()
        if status and exception[0] is None:
            raise RuntimeError(f"BounceFilter harness exited with {status}")


def accepted_edits(events, blocked):
    shown = ""
    for index, event in enumerate(events):
        kind, key = event["kind"], event["key"]
        if kind != "down":
            yield event
            continue
        yield event | {"decision": "bounce" if index in blocked else "accepted"}
        if index in blocked:
            continue
        if key == "Backspace" and shown:
            start, removed, inserted, operation = len(shown) - 1, shown[-1], "", "deleteContentBackward"
        elif len(key) == 1 and key.isprintable():
            start, removed, inserted, operation = len(shown), "", key, "insertText"
        else:
            continue
        shown = shown[:start] + inserted
        yield {"kind": "edit", "key": operation, "ms": event["ms"],
               "edit": {"start": start, "removed": removed, "inserted": inserted, "after": shown}}


def oracle(row):
    if "truth" in row:
        labels = {"intentional": "intentional", "bounce": "accidental"}
        return {item["event_id"]: labels[item["kind"]] for item in row["truth"] if item["kind"] in labels}
    return {item["event_id"]: item["label"] for item in row.get("repeat_labels", [])}


def bounce_comparison(panels, browser, holdout=4):
    settings = config()
    default, _, penalty, train_gate, validate_gate, _ = settings
    results = {}
    for panel, profiles in panels.items():
        totals = defaultdict(Counter)
        coverage = Counter()
        for records in profiles.values():
            state = new_state()
            history = []
            coverage["profiles"] += 1
            if len(records) <= holdout:
                coverage["short_history"] += 1
            calibration_limit = 0 if panel.endswith("_chronology_unknown") else max(0, len(records) - holdout)
            for index, record in enumerate(records):
                events = physical_events(record)
                source_ids = [event.get("id", event.get("event_id")) for event in record["events"]]
                personal = state["personal_ms"] if state["personal_ms"] is not None else default
                gaps = dict((i, gap) for i, _, gap in repeat_gaps(events))
                truth = oracle(record)
                if index < calibration_limit:
                    blocked, = browser.run(events, [{"threshold": personal, "keys": state["keys"]}])
                    trace = list(accepted_edits(events, blocked))
                    labels = observations(record["target"], trace)
                    coverage["calibration_attempts"] += 1
                    calibration_candidates = sum(source_ids[i] in truth for i in gaps)
                    coverage["calibration_labelled_opportunities"] += calibration_candidates
                    coverage.update("heuristic_" + label["label"] for label in labels)
                    for label in labels:
                        original = sum(event["kind"] != "edit" for event in trace[:label["event"]])
                        trusted = truth.get(source_ids[original])
                        if trusted:
                            coverage["heuristic_agrees" if trusted == label["label"] else "heuristic_disagrees"] += 1
                    history.append((index + 1, labels))
                    calibrate(state, history, settings)
                    continue
                policies = {"off": (0, {}), "default": (default, {}),
                            "personal_global": (personal, {}), "per_key": (personal, state["keys"])}
                coverage["scored_attempts"] += 1
                coverage["scored_opportunities"] += len(gaps)
                coverage["scored_labelled"] += sum(source_ids[i] in truth for i in gaps)
                for (name, (threshold, keys)), blocked in zip(policies.items(), browser.run(
                    events, [{"threshold": threshold, "keys": keys} for threshold, keys in policies.values()],
                ), strict=True):
                    expected = {i for i, gap in gaps.items() if gap < keys.get(events[i]["code"], threshold)}
                    if blocked != expected:
                        raise AssertionError("TypeScript BounceFilter and Python repeat_gaps diverge")
                    for i in gaps:
                        label = truth.get(source_ids[i])
                        if label in {"intentional", "accidental"}:
                            totals[name][label + ("_blocked" if i in blocked else "_allowed")] += 1
            observations_by_label = Counter(label["label"] for _, labels in history for label in labels)
            coverage["met_training_count_gate"] += train_gate.met(
                observations_by_label, sum(bool(labels) for _, labels in history),
            )
            coverage["met_later_validation_gate"] += blocks(history, train_gate, validate_gate, 0) is not None
            coverage["validation_checked"] += bool(state["checks"])
            coverage["personalized"] += state["personal_ms"] is not None
            coverage["per_key"] += bool(state["keys"])
        for counter in totals.values():
            for label in ("intentional", "accidental"):
                eligible = counter[label + "_blocked"] + counter[label + "_allowed"]
                counter[label + "_observations"] = eligible
                counter[label + "_suppression_rate"] = counter[label + "_blocked"] / eligible if eligible else None
            counter["weighted_loss"] = penalty * counter["intentional_blocked"] + counter["accidental_allowed"]
        results[panel] = {"coverage": coverage, "conditions": totals,
                          "label_type": "observed proxy" if panel.startswith("real") else "synthetic oracle",
                          "default_ms": default, "false_suppression_cost": penalty}
    return results


def word_candidates(row):
    """Replay edits and preserve which glyphs were visible at each word decision."""
    shown = ""
    glyph_ids = []
    snapshots = []
    for index, event in enumerate(row["events"]):
        if event["kind"] != "down":
            continue
        key = event["key"]
        if key == "Backspace":
            shown = shown[:-1]
            if glyph_ids:
                glyph_ids.pop()
        elif len(key) == 1 and key.isprintable():
            if key.isspace() and shown and not shown[-1].isspace():
                match = LAST_WORD.search(shown)
                if match:
                    prefix = shown[:match.start(1)]
                    previous = re.search(r"[A-Za-z]{1,24}$", prefix.rstrip())
                    snapshots.append((match[1], previous[0] if previous else "", WORD.findall(prefix),
                                      tuple(glyph_ids[match.start(1):])))
            shown += key
            glyph_ids.append(index)
    return snapshots, shown, glyph_ids


def distances(observed, expected):
    """Token edit distances to every expected prefix."""
    prior = list(range(len(expected) + 1))
    for i, word in enumerate(observed, start=1):
        row = [i]
        for j, target in enumerate(expected, start=1):
            row.append(min(row[-1] + 1, prior[j] + 1, prior[j - 1] + (word != target)))
        prior = row
    return prior


def labelled_words(row, snapshots):
    targets = WORD.findall(row["target"].lower())
    seen = set()
    for word, previous, prefix, glyph_ids in snapshots:
        scores = distances([item.lower() for item in prefix], targets)
        best = min(scores)
        positions = [i for i, value in enumerate(scores) if value == best]
        if len(positions) == 1 and positions[0] < len(targets) and positions[0] not in seen:
            position, = positions
            seen.add(position)
            yield word, previous, targets[position], glyph_ids


@lru_cache(maxsize=8192)
def live_word(word, previous):
    priors = research_artifacts()
    proposal = correction(word, previous, language=priors.get("language"), population=priors.get("edits"))
    if proposal and proposal["automatic"] and proposal["margin"] >= priors.get("margin", .18):
        return proposal["replacement"]
    return word


def error_type(target, observed):
    _, path = align(target, observed)
    kinds = set()
    for expected, actual in path:
        if expected == actual:
            continue
        if not expected:
            kinds.add("repeat_insertion" if actual * 2 in observed else "insertion")
        elif not actual:
            kinds.add("omission")
        elif len(expected) == len(actual) == 2 and expected == actual[::-1]:
            kinds.add("transposition")
        else:
            kinds.add("substitution")
    return next(iter(kinds)) if len(kinds) == 1 else "mixed"


def correction_comparison(rows):
    counts = defaultdict(Counter)
    finals = defaultdict(Counter)
    for row in rows:
        snapshots, submitted, original_ids = word_candidates(row)
        positions = {identity: i for i, identity in enumerate(original_ids)}
        replacements = defaultdict(list)
        overrides = set()
        for raw, previous, target, glyph_ids in labelled_words(row, snapshots):
            correct = raw.lower() == target
            kind = "correct" if correct else error_type(target, raw.lower())
            for label, output in (("off", raw), ("dictionary", dictionary(raw)), ("live_ranker", live_word(raw, previous))):
                output = output.lower()
                if output != raw.lower():
                    retained = [positions.get(identity) for identity in glyph_ids]
                    begin = retained[0]
                    if begin is not None and retained == list(range(begin, begin + len(glyph_ids))):
                        replacements[label].append((begin, begin + len(glyph_ids), output))
                    else:
                        overrides.add(label)
                for scope in ("all", kind):
                    result = counts[label, scope]
                    changed = output != raw.lower()
                    result["words"] += 1
                    result["target_characters"] += len(target)
                    result["wrong_before"] += not correct
                    result["changes"] += changed
                    result["true_fixes"] += not correct and output == target
                    result["false_edits"] += correct and changed
                    result["remaining_edits"] += align(target, output)[0]
        target_text = " ".join(row["target"].casefold().split()).rstrip(".")
        if target_text:
            for label in ("off", "dictionary", "live_ranker"):
                out = submitted
                for start, end, new in sorted(replacements[label], reverse=True):
                    out = out[:start] + new + out[end:]
                report = finals[label]
                report["attempts"] += 1
                report["target_characters"] += len(target_text)
                report["remaining_edits"] += align(target_text, " ".join(out.casefold().split()).rstrip("."))[0]
                report["attempts_with_later_edits_superseding_changes"] += label in overrides
    results = defaultdict(dict)
    for (label, scope), result in counts.items():
        results[label][scope] = dict(result) | {
            "precision": result["true_fixes"] / result["changes"] if result["changes"] else None,
            "recall": result["true_fixes"] / result["wrong_before"] if result["wrong_before"] else None,
            "remaining_decision_word_cer": result["remaining_edits"] / result["target_characters"],
        }
    for label, report in finals.items():
        results[label]["frozen_human_edits_counterfactual"] = dict(report) | {
            "final_cer": report["remaining_edits"] / report["target_characters"],
        }
    return results


def adaptive_comparison(profiles):
    results = defaultdict(lambda: defaultdict(list))
    for source in profiles.values():
        prompts = list(dict.fromkeys(item["target"] for item in source))
        if len(prompts) < 8:
            continue
        trials = {item["target"]: item for item in source}
        for method in ("fixed", "adaptive"):
            history, selected = [], set()
            for index in range(8):
                menu = [prompt if i not in selected else "" for i, prompt in enumerate(prompts)]
                suggestion = recommend(history, method, prompts=menu)
                ident = suggestion["id"]
                row = trials[prompts[ident]]
                selected.add(ident)
                stats = practice_stats(row["target"], row["raw_text"], row["events"],
                                       sum(e["kind"] == "down" and e["key"] == "Backspace" for e in row["events"]))
                if index >= 3:
                    output = results[method]
                    elapsed = row["events"][-1]["ms"] - next(event["ms"] for event in row["events"] if event["kind"] == "down")
                    output["realized_seconds"].append(elapsed / 1000)
                    output["first_pass_cer"].append(align(row["target"], row["raw_text"])[0] / len(row["target"]))
                    if suggestion["estimated_seconds"] is not None:
                        output["absolute_duration_error_seconds"].append(abs(elapsed / 1000 - suggestion["estimated_seconds"]))
                    profile = build_profile(history)
                    for key, n in stats["exposure"].items():
                        predicted = profile.rate(key)
                        misses = stats["errors"].get(key, 0)
                        output["difficulty_brier"].append((misses * (1 - predicted)**2 + (n - misses) * predicted**2) / n)
                history.insert(0, {"phrase_id": ident, "practice": stats})
    return {name: {key: {"n": len(values), "mean": mean(values)} for key, values in metrics.items()}
            for name, metrics in results.items()}


def unigram_predictor(fit_rows):
    counts = Counter()
    for prompt in {row["target"].lower() for row in fit_rows}:
        counts.update(WORD.findall(prompt))
    ordered = sorted(counts, key=lambda word: (-counts[word], word))

    @lru_cache(maxsize=4096)
    def predict(prefix, previous, k):
        return tuple(word for word in ordered if word.startswith(prefix))[:k]

    return predict


def prediction_comparison(rows, predict, difficult):
    totals = Counter()
    for row in rows:
        snapshots, _, _ = word_candidates(row)
        for observed, previous, wanted, _ in labelled_words(row, snapshots):
            if len(observed) < 2 or len(wanted) < 3:
                continue
            prefix = observed[:2].lower()
            predicted = predict(prefix, previous.lower(), 5)
            totals["eligible_prefixes"] += 1
            for k in (1, 3, 5):
                totals[f"hits_at_{k}"] += wanted in predicted[:k]
            if wanted in predicted:
                totals["theoretical_keystrokes_saved_at_5"] += max(0, len(wanted) - 3)
                totals["difficult_transitions_avoided_at_5"] += sum(
                    a + b in difficult for a, b in pairwise(wanted[1:])
                )
    n = totals["eligible_prefixes"]
    return dict(totals) | {f"accuracy_at_{k}": totals[f"hits_at_{k}"] / n if n else None for k in (1, 3, 5)}
