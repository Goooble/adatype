"""Read-only audit of the frozen motor-first artifacts, from the repository root."""
from collections import Counter, defaultdict
from csv import DictReader
from dataclasses import replace
from difflib import SequenceMatcher
from hashlib import file_digest, sha256
from itertools import combinations
from io import TextIOWrapper
import json
from pathlib import Path
from random import Random
import re
from zipfile import ZipFile

import joblib
import numpy as np
from scipy.stats import wasserstein_distance

# Reuse prediction code and the historical generator, not their evaluators.
from motor_correction import legacy, ranker, update
from simulation_dataset import simulation_inputs
from simulator import profiles, simulate
from typing_model import language_counts

DATA = Path(__file__).resolve().parents[1] / "data" / "processed"
RAW = DATA.parent / "raw"
RUN = DATA / "motor_first"
SPLITS = ("train", "validation", "test")
GAPS = ("1000", "2000", "5000")


def load(name):
    return json.loads((RUN / name).read_text())


def disjoint(groups):
    for (name, left), (other, right) in combinations(groups.items(), 2):
        assert not left & right, (name, other, len(left & right))


def partition(person):
    return np.searchsorted([180, 218], sha256(person.encode()).digest()[0], side="right")


def archive_separation(mendeley, neuro):
    def timing_members(archive):
        return {Path(name).name: name for name in archive.namelist()
                if re.fullmatch(r"[A-Z0-9]{10}_\d{4}\.txt", Path(name).name)}

    def digest(person):
        return sha256(person.encode()).hexdigest()[:20]

    with ZipFile(RAW / "mendeley/Archived Users.zip") as metadata:
        cases = {Path(name).stem[5:] for name in metadata.namelist()
                 if Path(name).name.startswith("User_") and re.search(
                     r"^\s*Parkinson(?:s|'s)?(?: Disease)?\s*:?\s*true\s*$",
                     metadata.read(name).decode("utf-8-sig", errors="replace"), re.I | re.M)}
    assembled = RAW / "mendeley/timing.zip"
    parts = sha256()
    for number in range(1, 14):
        with (assembled.parent / f"Archived Data.zip.{number:03}").open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                parts.update(chunk)
    with assembled.open("rb") as source:
        assert file_digest(source, "sha256").digest() == parts.digest()
    with ZipFile(assembled) as canonical, ZipFile(RAW / "tappy/Archived-Data.zip") as historical:
        newer, older = timing_members(canonical), timing_members(historical)
        shared = newer.keys() & older.keys()
        identical = sum(sha256(canonical.read(newer[name])).digest() ==
                        sha256(historical.read(older[name])).digest() for name in shared)
        mendeley_ids = {name.split("_")[0] for name in newer}
        tappy_ids = {name.split("_")[0] for name in older}
        assert older.keys() <= newer.keys() and tappy_ids <= mendeley_ids
        print(f"Tappy overlap: {len(tappy_ids)} participants, {len(shared)} filenames, {identical} byte-identical")
        eligible = {digest("mendeley:" + p) for p in cases & mendeley_ids}
        assert all(set(bank) <= eligible for bank in mendeley.values())

    with ZipFile(RAW / "nqmitcsxpd/neuroQWERTY.zip") as archive:
        members = {(name.split("/")[0], Path(name).name) for name in archive.namelist()}
        visits = defaultdict(set)
        for name in archive.namelist():
            if "/GT_Data" not in name:
                continue
            cohort = name.split("/")[0]
            with TextIOWrapper(archive.open(name), encoding="utf-8-sig") as source:
                for row in DictReader(source):
                    if row["gt"].casefold() != "true":
                        continue
                    for column, value in row.items():
                        if column.startswith("file_") and value:
                            visit = cohort, value.strip()
                            assert visit in members
                            visits[digest(f"neuro:{cohort}:{row['pID']}")].add(visit)
        assert sum(map(len, visits.values())) == len(set().union(*visits.values()))
        assert all(set(bank) <= visits.keys() for bank in neuro.values())
        print(f"neuroQWERTY archive: {len(visits)} eligible people, "
              f"{sum(len(files) > 1 for files in visits.values())} with repeat visits")


def stream_splits(mendeley):
    manifest = load("simulation-manifest.json")
    with (RUN / "mendeley.json").open("rb") as bank:
        assert manifest["empirical_bank_sha256"] == sha256(bank.read()).hexdigest()
    donors, prompts, profiles_by_split = {}, {}, {}
    all_rows = {}
    for number, split in enumerate(SPLITS):
        digest, by_profile = sha256(), defaultdict(list)
        with (RUN / f"{split}.jsonl").open("rb") as source:
            for line in source:
                digest.update(line)
                row = json.loads(line)
                by_profile[row["profile"]].append(row)
        info = manifest["splits"][split]
        assert digest.hexdigest() == info["sha256"]
        assert len(by_profile) == info["profiles"]
        assert sum(map(len, by_profile.values())) == info["trials"]
        for rows in by_profile.values():
            assert [r["trial"] for r in rows] == list(range(manifest["trials_per_profile"]))
            assert len({r["target"].casefold() for r in rows}) == len(rows)
            assert len({r["donor"] for r in rows}) == 1
        donors[split] = {r["donor"] for rows in by_profile.values() for r in rows}
        assert all(p in mendeley["2000"] and partition(p) == 0 and
                   partition("synthetic:" + p) == number for p in donors[split])
        prompts[split] = {r["target"].casefold() for rows in by_profile.values() for r in rows}
        profiles_by_split[split] = set(by_profile)
        all_rows[split] = by_profile
        print(split, "synthetic profiles/trials/prompts/donors:",
              len(by_profile), info["trials"], len(prompts[split]), len(donors[split]))
    for groups in (donors, prompts, profiles_by_split):
        disjoint(groups)
    return all_rows, manifest["calibration_trials"], prompts


def timing_rows(blocks):
    result = []
    for block in blocks:
        logged = np.log(block)
        for index in range(4, len(block)):
            holds, gaps = logged[index - 4:index].T
            result.append(([gaps[-1], gaps.mean(), gaps.std(), holds.mean()], block[index][1]))
    x, y = zip(*result)
    return np.asarray(x), np.asarray(y)


def ridge_parameters(train, feature_count):
    center = np.mean([x[:, :feature_count].mean(axis=0) for x, _ in train.values()], axis=0)
    target_center = np.mean([np.log(y).mean() for _, y in train.values()])
    # Independent normal-equation check. Per-person mean products implement equal weighting.
    gram, cross = np.eye(feature_count), np.zeros(feature_count)
    for x, y in train.values():
        centered = x[:, :feature_count] - center
        gram += centered.T @ centered / len(y)
        cross += centered.T @ (np.log(y) - target_center) / len(y)
    coef = np.linalg.solve(gram, cross)
    return coef, target_center - center @ coef


def compare_causal(dataset, raw, params):
    """Compare features available at the last keydown, without using its release."""
    coef, intercept = params
    losses, rollover, pairs = [], 0, 0
    for person, (x, y) in dataset.items():
        eligible = [(prior[0], current[1]) for block in raw[person]
                    for i, (prior, current) in enumerate(zip(block, block[1:]), 1) if i >= 4]
        rollover += sum(hold > gap for hold, gap in eligible)
        pairs += len(eligible)
        diagnostic = np.abs(np.exp(x[:, :3] @ coef + intercept) - y).mean()
        losses.append(diagnostic)
    return np.mean(losses), rollover / pairs


def timing_metrics(mendeley, neuro, reported):
    frozen = joblib.load(RUN / "timing-model.joblib")
    assert frozen["features"] == ["log_previous_gap", "mean_log_gaps", "sd_log_gaps", "mean_log_holds"]
    for gap in GAPS:
        groups = {split: {} for split in SPLITS}
        for person, blocks in mendeley[gap].items():
            groups[SPLITS[partition(person)]][person] = timing_rows(blocks)
        external = {person: timing_rows(blocks) for person, blocks in neuro[gap].items()}
        disjoint({name: set(group) for name, group in (groups | {"external": external}).items()})
        train = groups["train"]
        coef, intercept = ridge_parameters(train, 4)
        gap_only = ridge_parameters(train, 3) if gap == "2000" else None
        pooled = np.median([np.median([pair[1] for block in mendeley[gap][p] for pair in block])
                            for p in train])
        if gap == "2000":
            np.testing.assert_allclose(coef, frozen["ridge"].coef_, atol=1e-10)
            np.testing.assert_allclose([intercept, pooled], [frozen["ridge"].intercept_, frozen["pooled"]])
        for label, dataset in {"validation": groups["validation"], "mendeley_test": groups["test"],
                               "neuroqwerty_external": external}.items():
            losses = []
            for x, y in dataset.values():
                predictions = np.stack([np.full(len(y), 230), np.full(len(y), pooled), np.exp(x[:, 1]),
                                        np.exp(x @ coef + intercept)])
                losses.append(np.abs(predictions - y).mean(axis=1))
            names = ("old_constant_230", "population_median", "recent_geometric_mean", "ridge")
            means = dict(zip(names, np.mean(losses, axis=0)))
            if label == "validation":
                assert min(means, key=means.get) == reported[gap]["selected_on_validation"] == "ridge"
            for name, mae in means.items():
                expected = reported[gap][label][name]
                np.testing.assert_allclose(mae, expected["participant_balanced_mae_ms"], atol=1e-10)
                assert expected["participants"] == len(dataset)
                assert expected["observations"] == sum(len(y) for _, y in dataset.values())
            delta = np.asarray(losses)[:, 2] - np.asarray(losses)[:, 3]
            rng = np.random.default_rng(42)
            low, high = np.percentile(rng.choice(delta, (5000, len(delta))).mean(axis=1), [2.5, 97.5])
            print(gap, label, f"n={len(delta)} recent={means[names[2]]:.2f} ridge={means['ridge']:.2f}",
                  f"paired MAE improvement {delta.mean():.2f} ms (95% bootstrap {low:.2f} to {high:.2f})")
            if gap_only:
                raw = neuro[gap] if label == "neuroqwerty_external" else mendeley[gap]
                mae, rollover = compare_causal(dataset, raw, gap_only)
                print(f"  Gap-only Ridge diagnostic MAE {mae:.2f} ms. "
                      f"Last hold overlaps the target press in {rollover:.2%} of rows.")


def replay(row):
    held, text, initial, filtered = set(), [], [""], [""]
    clock = 0
    for ms, action, key, repeat, repair in row["events"]:
        assert ms >= clock
        clock = ms
        physical = key.lower()
        if action == "up":
            assert not repeat
            held.remove(physical)
            continue
        assert action == "down" and repeat == (physical in held)
        held.add(physical)
        if key == "Backspace":
            text.pop()
        elif key != "Shift":
            text.append(key)
        if repair or key == "Shift":
            continue
        if key == " ":
            initial.append("")
            filtered.append("")
        else:
            initial[-1] += key
            if not (repeat and re.fullmatch(r"[a-zA-Z]", key)):
                filtered[-1] += key
    assert not held
    assert initial == [w["initial"] for w in row["words"]]
    assert filtered == [w["filtered"] for w in row["words"]]
    assert "".join(text) == " ".join(w["final"] for w in row["words"])
    return filtered


def fidelity_metrics(rows, mendeley, neuro, expected):
    new, old = defaultdict(list), defaultdict(list)
    hits, opportunities = Counter(), Counter()
    for split, profiles_in_split in rows.items():
        for profile, trials in profiles_in_split.items():
            for row in trials:
                replay(row)
                rate = str(row["rate"])
                hits[rate] += len(row["injected"])
                opportunities[rate] += row["error_opportunities"]
                if split == "test" and row["rate"] == 0:
                    new[profile].extend((hold, stamp - previous[0]) for previous, (stamp, hold)
                                        in zip(row["physical"], row["physical"][1:]))
                    legacy_profile = profiles(profile, 1, hold=102, latency=230)[0]
                    observations = simulate(row["target"], replace(legacy_profile, severity=0),
                                            row["trial"])["observations"][1:]
                    old[profile].extend((event["hold"], event["latency"]) for event in observations)
    assert hits["0"] == 0 and len(new) == expected["zero_error_test_profiles"]
    assert expected["verified_trials"] == sum(len(trials) for group in rows.values() for trials in group.values())
    for rate, info in expected["injection_check"].items():
        assert info == {"events": hits[rate], "opportunities": opportunities[rate],
                        "realized_rate": hits[rate] / opportunities[rate]}

    def sample(group):
        rng = Random(42)
        return np.array([pair for pairs in group.values() for pair in rng.choices(pairs, k=150)])

    references = {
        "mendeley_test": {p: blocks for p, blocks in mendeley["2000"].items() if partition(p) == 2},
        "neuroqwerty_external": neuro["2000"],
    }
    samples = {name: sample({p: [pair for block in blocks for pair in block] for p, blocks in group.items()})
               for name, group in references.items()}
    simulators = {"legacy_simulator": sample(old), "motor_simulator": sample(new)}
    for name, values in (samples | simulators).items():
        for axis, key in enumerate(("hold", "interkey")):
            np.testing.assert_allclose(np.percentile(values[:, axis], [10, 50, 90]),
                                       expected["quantiles_ms"][name][key])
    for name, reference in samples.items():
        for model, values in simulators.items():
            for axis, key in enumerate(("hold", "interkey")):
                score = wasserstein_distance(reference[:, axis], values[:, axis])
                np.testing.assert_allclose(score, expected["wasserstein_ms"][name][model][key])
    print("Timing fidelity, injection rates, and event replay verified.")


def edit_distance(a, b):
    """Unit-cost edit distance with adjacent transpositions, using rolling rows."""
    if a == b:
        return 0
    earlier, prior = None, list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        current = [i]
        for j, other in enumerate(b, 1):
            cost = min(prior[j] + 1, current[-1] + 1, prior[j - 1] + (char != other))
            if i > 1 and j > 1 and char == b[j - 2] and a[i - 2] == other:
                cost = min(cost, earlier[j - 2] + 1)
            current.append(cost)
        earlier, prior = prior, current
    return prior[-1]


def correction_metrics(rows, calibration, prompts):
    model, report = load("correction-model.json"), load("correction-evaluation.json")
    assert {p.casefold() for p in model["train_prompt_language"]} == prompts["train"]
    assert model["thresholds"] == report["selected_thresholds"]
    exposures = Counter(model["exposures"])
    edits = Counter({(a, b): count for a, b, count in model["edits"]})
    training = Counter(), Counter()
    for trials in rows["train"].values():
        for trial in trials:
            for word in trial["words"]:
                update(word["target"], word["initial"], *training)
    assert training == (exposures, edits)
    language = language_counts(model["train_prompt_language"])
    shared = ranker(exposures, edits, language)
    legacy_prompts = simulation_inputs()[0]
    legacy_exposure = {p.casefold() for s in ("train", "validation") for p in legacy_prompts[s]}
    shared_test_prompts = legacy_exposure & prompts["test"]
    print(f"Legacy training/threshold-selection overlap with motor-first test: {len(shared_test_prompts)} prompts")

    for split in ("validation", "test"):
        reported = {"all": report[split]} if split == "validation" else report[split]
        totals = defaultdict(Counter)
        for trials in rows[split].values():
            personal = Counter(), Counter()
            for trial in trials[:calibration]:
                for word in trial["words"]:
                    update(word["target"], word["initial"], *personal)
            individual = ranker(exposures, edits, language, personal)
            for trial in trials[calibration:]:
                words = trial["words"]
                initial = [w["initial"] for w in words]
                pairs = list(zip(initial, [""] + initial[:-1]))
                proposals = {"legacy_automatic": [legacy(*p) for p in pairs], "off": initial,
                             "repeat_filter": [w["filtered"] for w in words]}
                for kind, predictor in (("pooled", shared), ("personalized", individual)):
                    ranked = [predictor(*pair) for pair in pairs]
                    for method in reported["all"]:
                        if method.startswith(kind + "@"):
                            threshold = float(method.split("@")[1])
                            proposals[method] = [new if margin >= threshold else before
                                                 for before, (new, margin) in zip(initial, ranked)]
                scores = {}
                for method, changed in proposals.items():
                    key = tuple(changed)
                    if key not in scores:
                        scores[key] = score(trial, changed)
                    for cohort in ("all", trial["family"]):
                        totals[cohort, method].update(scores[key])
                    if split == "test" and trial["target"].casefold() not in shared_test_prompts:
                        totals["unshared", method].update(scores[key])
        for cohort, methods in reported.items():
            for method, values in methods.items():
                counts = totals[cohort, method]
                computed = counts | {
                    "final_cer": counts["final_errors"] / counts["characters"],
                    "pre_repair_cer": counts["assisted_before_repair_errors"] / counts["characters"],
                    "false_changes_per_100_words": 100 * counts["false_changes"] / counts["words"],
                    "change_precision": counts["correct_changes"] / counts["changes"] if counts["changes"] else None,
                    "correction_recall": counts["correct_changes"] / counts["initial_wrong_words"]
                    if counts["initial_wrong_words"] else None,
                    "manual_actions_per_trial": counts["manual_actions"] / counts["trials"],
                    "simulated_effective_wpm": counts["wpm_sum"] / counts["trials"],
                }
                for key, value in values.items():
                    if value is None:
                        assert computed[key] is None
                    else:
                        np.testing.assert_allclose(computed[key], value, atol=1e-10, err_msg=f"{cohort}/{method}/{key}")
        if split == "validation":
            for kind, selected in model["thresholds"].items():
                cap = report["validation_false_changes_cap_per_100_words"]
                eligible = [(counts["assisted_before_repair_errors"], -float(method.split("@")[1]))
                            for (cohort, method), counts in totals.items() if cohort == "all" and
                            method.startswith(kind + "@") and 100 * counts["false_changes"] <= cap * counts["words"]]
                assert -min(eligible)[1] == selected
        else:
            for method in reported["all"]:
                count = totals["unshared", method]
                print(f"  Unshared prompts: {method} CER {count['final_errors'] / count['characters']:.3%}, "
                      f"{count['trials']} trials")
        print(f"Synthetic correction {split} metrics verified.")
    aalto_metrics(shared, model["thresholds"]["pooled"], report["aalto_secondary"], prompts)


def score(row, changed):
    counts = Counter(trials=1, characters=len(row["target"]), words=len(changed))
    elapsed = row["elapsed_ms"] - row["repair_ms"]
    submitted = []
    for word, output in zip(row["words"], changed, strict=True):
        intended, before = word["target"], word["initial"]
        made_edit = output != before
        counts["changes"] += made_edit
        counts["initial_wrong_words"] += before != intended
        counts["correct_changes"] += made_edit and output == intended
        counts["false_changes"] += made_edit and before == intended
        counts["wrong_replacements"] += made_edit and output != intended and before != intended
        if output != intended and word["repair_actions"]:
            common = next((i for i, pair in enumerate(zip(output, intended)) if pair[0] != pair[1]),
                          min(len(output), len(intended)))
            manual = len(output[common:]) + len(intended[common:])
            elapsed += manual * word["repair_ms"] / word["repair_actions"]
            counts["manual_actions"] += manual
            output = intended
        submitted.append(output)
    counts["assisted_before_repair_errors"] = edit_distance(row["target"], " ".join(changed))
    counts["final_errors"] = edit_distance(row["target"], " ".join(submitted))
    counts["wpm_sum"] = 12000 * max(0, counts["characters"] - counts["final_errors"]) / max(1, elapsed)
    return counts


def aalto_metrics(predict, threshold, reported, synthetic_prompts):
    with (DATA / "aalto.jsonl").open() as source:
        rows = [json.loads(line) for line in source]
    for key in ("participant", "target"):
        disjoint({s: {r[key] for r in rows if r["split"] == s} for s in SPLITS})
    groups = defaultdict(list)
    for row in rows:
        if row["split"] == "test" and row["replay_verified"]:
            groups[row["participant"]].append(row)
    measured = defaultdict(Counter)
    for trials in groups.values():
        for row in sorted(trials, key=lambda r: r["started_ms"] or r["trial"])[2:]:
            assert row["target"].casefold() not in synthetic_prompts["train"]
            matches = list(re.finditer(r"[A-Za-z]+", row["typed"]))
            pairs = [(m.group(), matches[i - 1].group() if i else "") for i, m in enumerate(matches)]
            alternatives = [predict(*pair) for pair in pairs]
            outputs = {"off": [p[0] for p in pairs], "legacy_automatic": [legacy(*p) for p in pairs],
                       "motor_pooled": [new if confidence >= threshold else old
                                        for (new, confidence), (old, _) in zip(alternatives, pairs)]}
            before = row["typed"].split()
            blocks = SequenceMatcher(None, row["target"].split(), before, autojunk=False).get_matching_blocks()
            aligned = [i for block in blocks for i in range(block.b, block.b + block.size)]
            for name, replacements in outputs.items():
                after = row["typed"]
                for match, word in reversed(list(zip(matches, replacements))):
                    after = after[:match.start()] + word + after[match.end():]
                measured[name].update(errors=edit_distance(row["target"], after), chars=len(row["target"]),
                                      false_word_changes=sum(before[i] != after.split()[i] for i in aligned),
                                      already_correct_words=len(aligned), trials=1)
    for name, counts in measured.items():
        assert counts | {"cer": counts["errors"] / counts["chars"]} == reported[name]
    print("Aalto secondary metrics verified.")


def main():
    mendeley, neuro = (load(f"{source}.json")["gaps"] for source in ("mendeley", "neuroqwerty"))
    archive_separation(mendeley, neuro)
    rows, calibration, prompts = stream_splits(mendeley)
    report = load("timing-evaluation.json")
    timing_metrics(mendeley, neuro, report["timing"])
    fidelity_metrics(rows, mendeley, neuro, report["fidelity"])
    correction_metrics(rows, calibration, prompts)


if __name__ == "__main__":
    main()
