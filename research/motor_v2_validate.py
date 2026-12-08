"""Participant-balanced distribution checks for motor simulator v2."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from hashlib import sha256
from math import isfinite
from pathlib import Path

import numpy as np

from motor_v2_data import align, comparison_text

SEED = 702
BOOTSTRAPS = 2_000
TIMING_LIMIT_MS = 5_000
MIN_PEOPLE = 5
EDIT_KINDS = (
    "insertion", "deletion", "adjacent_substitution", "nonadjacent_substitution",
    "transposition", "duplicate",
)
TIMING_METRICS = (
    "wpm", "active_wpm", "hold_ms", "inter_key_ms", "flight_ms", "rollover_pct",
    "same_key_release_to_press_ms", "hold_iqr_ms", "inter_key_iqr_ms",
    "between_attempt_iki_iqr_ms", "same_key_at_1_ms_pct", "same_key_at_5_ms_pct",
    "same_key_under_33_ms_pct",
)
TEXT_METRICS = (
    "final_cer_pct", "first_cer_pct", "backspaces_per_100_chars",
    "repair_episodes_per_100_chars", "burst_runs_per_100_chars",
    "errors_in_bursts_pct", "first_candidate_duplicate_per_100_chars",
    *(f"first_{kind}_per_100_chars" for kind in EDIT_KINDS),
)


def participant(row):
    profile = row.get("profile")
    fallbacks = (
        row.get("person"), row.get("participant"),
        profile.get("id", profile.get("person")) if isinstance(profile, Mapping) else profile,
    )
    for value in fallbacks:
        if value is not None:
            return str(value)
    raise ValueError("Validation record is missing a participant or profile ID")


def stroke_pairs(row):
    if "strokes" in row:
        return [read_stroke(stroke) for stroke in row["strokes"]]

    pending = {}
    strokes = []
    for event in row.get("events", ()):
        kind, key = event["kind"], event["key"]
        token = event.get("stroke_id") or event.get("code") or key
        if kind == "down" and not event.get("repeat"):
            pending[token] = event
        elif kind == "up" and token in pending:
            press = pending.pop(token)
            strokes.append((press.get("code"), press["key"], press["ms"], event["ms"]))
    return strokes


def read_stroke(stroke):
    if isinstance(stroke, Mapping):
        return stroke.get("code"), stroke["key"], stroke["down"], stroke["up"]
    key, down, up = stroke
    return None, key, down, up


def finite_time(value):
    return isinstance(value, (int, float)) and isfinite(value)


def timing_samples(row, counts):
    values = defaultdict(list)
    strokes = sorted(stroke_pairs(row), key=stroke_timestamp)
    holds, gaps, flights, repeats = [], [], [], []
    previous = None
    for current in strokes:
        code, key, down, up = current
        if len(key) != 1 or not key.isprintable():
            if key.casefold() not in {"shift", "shiftleft", "shiftright"}:
                previous = None
            continue
        counts["candidate_printable_holds"] += 1
        if finite_time(down) and finite_time(up) and 0 <= (hold := up - down) <= TIMING_LIMIT_MS:
            holds.append(hold)
        else:
            counts["excluded_printable_holds"] += 1
            previous = None
            continue
        if previous is not None:
            prior_code, prior_key, prior_down, prior_up = previous
            gap = down - prior_down
            counts["candidate_printable_gaps"] += 1
            if 0 <= gap <= TIMING_LIMIT_MS:
                flight = down - prior_up
                gaps.append(gap)
                flights.append(flight)
                prior_identity = prior_code or prior_key.casefold()
                identity = code or key.casefold()
                if identity == prior_identity and flight >= 0:
                    repeats.append(flight)
            else:
                counts["excluded_printable_gaps"] += 1
        previous = current

    values["hold_ms"] = holds
    values["inter_key_ms"] = gaps
    values["flight_ms"] = flights
    values["same_key_release_to_press_ms"] = repeats
    if holds:
        values["hold_iqr_ms"] = [iqr(holds)]
    if gaps:
        values["inter_key_iqr_ms"] = [iqr(gaps)]
    if flights:
        values["rollover_pct"] = [100 * sum(value < 0 for value in flights) / len(flights)]
    if repeats:
        for fixed in (1, 5):
            count = sum(abs(gap - fixed) < 1e-6 for gap in repeats)
            values[f"same_key_at_{fixed}_ms_pct"] = [100 * count / len(repeats)]
        values["same_key_under_33_ms_pct"] = [100 * sum(gap < 33 for gap in repeats) / len(repeats)]

    for label in row.get("repeat_labels", ()):
        provenance = label.get("provenance")
        duration = label.get("gap_ms")
        if provenance in {"intentional_proxy", "accidental_candidate"} and (
            finite_time(duration) and duration >= 0
        ):
            values[f"{provenance}_gap_ms"].append(duration)

    return values, strokes


def stroke_timestamp(stroke):
    return next((value for value in stroke[2:] if finite_time(value)), float("inf"))


def iqr(values):
    p25, p75 = np.percentile(values, (25, 75))
    return float(p75 - p25)


def burst_counts(operations):
    """Count clusters of at least two edits separated by at most one clean position."""
    ranges = sorted((edit["start"], edit["stop"]) for edit in operations)
    if not ranges:
        return 0, 0
    clusters = [1]
    anchor = max(ranges[0][0], ranges[0][1] - 1)
    for start, stop in ranges[1:]:
        if start - anchor <= 2:
            clusters[-1] += 1
        else:
            clusters.append(1)
        anchor = max(anchor, start, stop - 1)
    return sum(size >= 2 for size in clusters), sum(size for size in clusters if size >= 2)


def assess_bursts(rows, seed=SEED, *, reps=500):
    """Compare observed clustering with independently relocated edits in attempts."""
    attempts = []
    for row in rows:
        first = row.get("first_alignment")
        if row.get("status") != "verified" or not first or not first["unique"]:
            continue
        edits = first["operations"]
        length = len(comparison_text(row["target"]))
        if 2 <= len(edits) <= length:
            attempts.append((participant(row), length, edits))
    if not attempts:
        return {"participants": 0, "attempts_with_two_or_more_edits": 0, "status": "insufficient_support"}
    rng = metric_rng(seed, "burst-null")
    observed = defaultdict(list)
    expected = defaultdict(list)
    for person, length, edits in attempts:
        _, clustered = burst_counts(edits)
        observed[person].append(clustered / len(edits))
        widths = np.asarray([edit["stop"] - edit["start"] for edit in edits])
        null = []
        for _ in range(reps):
            starts = rng.choice(length, len(edits), replace=False)
            placed = [{"start": int(start), "stop": min(length, int(start + width))}
                      for start, width in zip(starts, widths)]
            null.append(burst_counts(placed)[1] / len(edits))
        expected[person].append(float(np.mean(null)))
    differences = np.asarray([np.mean(observed[person]) - np.mean(expected[person]) for person in sorted(observed)])
    boot = differences[rng.integers(len(differences), size=(reps, len(differences)))].mean(axis=1)
    return {
        "participants": len(observed), "attempts_with_two_or_more_edits": len(attempts),
        "observed_clustered_fraction": float(np.mean([np.mean(values) for values in observed.values()])),
        "relocated_edits_clustered_fraction": float(np.mean([np.mean(values) for values in expected.values()])),
        "paired_participant_difference_interval_95": np.quantile(boot, (.025, .975)).tolist(),
        "method": "Random distinct target positions within attempt, preserving each attempt's edit count and span widths.",
        "status": "exploratory" if len(observed) >= MIN_PEOPLE else "insufficient_support",
    }


def text_samples(row, strokes, counts):
    samples = {}
    target = row.get("target")
    typed = row.get("typed", row.get("final_text"))
    if target is None or typed is None:
        return samples
    length = len(comparison_text(target))
    if not length:
        return samples
    status = row.get("status", "verified")
    counts[f"text_status_{status}"] += 1
    if status == "truncated":
        return samples
    final = row.get("final_alignment") or align(comparison_text(target), comparison_text(typed))
    samples["final_cer_pct"] = [100 * final["distance"] / length]
    if status != "verified":
        return samples

    if strokes:
        entries = [stroke for stroke in strokes
                   if stroke[1].casefold() == "backspace" or (len(stroke[1]) == 1 and stroke[1].isprintable())]
        presses = [down for _, _, down, _ in entries if finite_time(down)]
        releases = [up for _, _, _, up in entries if finite_time(up)]
        if presses and releases:
            duration_ms = max(releases) - min(presses)
            if duration_ms > 0:
                samples["wpm"] = [12_000 * len(typed) / duration_ms]
        active_ms = sum(b - a for a, b in zip(presses, presses[1:]) if 0 < b - a <= 2_000)
        if active_ms > 0:
            samples["active_wpm"] = [12_000 * len(typed) / active_ms]
        backspaces = sum(key.casefold() == "backspace" for _, key, _, _ in strokes)
        repairs = sum(
            key.casefold() == "backspace" and (index == 0 or strokes[index-1][1].casefold() != "backspace")
            for index, (_, key, _, _) in enumerate(strokes)
        )
        samples["backspaces_per_100_chars"] = [100 * backspaces / length]
        samples["repair_episodes_per_100_chars"] = [100 * repairs / length]

    first = row.get("first_alignment")
    first_text = row.get("first_text", row.get("raw_text"))
    if first is None and first_text is not None:
        first = align(comparison_text(target), comparison_text(first_text))
    if first is None:
        counts["first_pass_unavailable"] += 1
        return samples
    counts["first_pass_available"] += 1
    samples["first_cer_pct"] = [100 * first["distance"] / length]
    operations = first["operations"]
    duplicates = sum(edit["kind"] == "duplicate" for edit in operations)
    samples["first_candidate_duplicate_per_100_chars"] = [100 * duplicates / length]
    if not first["unique"]:
        counts["first_pass_ambiguous"] += 1
        return samples

    distribution = Counter()
    for edit in operations:
        kind = edit["kind"]
        if kind == "substitution":
            adjacent = edit.get("adjacent", False)
            kind = "adjacent_substitution" if adjacent else "nonadjacent_substitution"
        if kind == "duplicate":
            distribution["insertion"] += 1
        distribution[kind] += 1
    for kind in EDIT_KINDS:
        samples[f"first_{kind}_per_100_chars"] = [100 * distribution[kind] / length]
    runs, clustered = burst_counts(operations)
    samples["burst_runs_per_100_chars"] = [100 * runs / length]
    if operations:
        samples["errors_in_bursts_pct"] = [100 * clustered / len(operations)]
    return samples


def summarize(rows):
    """Return valid samples per metric and subject, plus denominator diagnostics."""
    by_metric = defaultdict(lambda: defaultdict(list))
    attempt_medians = defaultdict(list)
    counts = Counter()
    people = set()
    for row in rows:
        person = participant(row)
        people.add(person)
        counts["attempts_or_blocks"] += 1
        if "metric_samples" in row:
            samples = row["metric_samples"]
        elif "timing_blocks" in row:
            samples = {"hold_ms": [], "inter_key_ms": []}
            for hold, gap in (pair for block in row["timing_blocks"] for pair in block):
                samples["hold_ms"].append(hold)
                samples["inter_key_ms"].append(gap)
        else:
            samples, strokes = timing_samples(row, counts)
            samples.update(text_samples(row, strokes, counts))
            if samples["inter_key_ms"]:
                attempt_medians[person].append(float(np.median(samples["inter_key_ms"])))
        for metric, values in samples.items():
            finite = [float(value) for value in values if isfinite(value)]
            if finite:
                by_metric[metric][person].extend(finite)
    for person, values in attempt_medians.items():
        if len(values) >= 2:
            by_metric["between_attempt_iki_iqr_ms"][person].append(iqr(values))
    counts["participants"] = len(people)
    return by_metric, dict(counts)


def metric_rng(seed, name):
    digest = sha256(f"{seed}:{name}".encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "big"))


def distribution(samples):
    ordered = [np.sort(values) for _, values in sorted(samples.items()) if values]
    if not ordered:
        return {"participants": 0, "samples": 0}
    values = np.concatenate(ordered)
    weights = np.concatenate([np.full(len(values), 1 / len(values)) for values in ordered])
    order = np.argsort(values)
    cumulative = np.cumsum(weights[order]) / len(ordered)
    indexes = np.searchsorted(cumulative, (0, .1, .25, .5, .75, .9, .99), side="left")
    boundaries = values[order[indexes]]
    medians = np.median([np.median(values) for values in ordered])
    return {
        "participants": len(ordered), "samples": len(values),
        **dict(zip(("min", "p10", "p25", "median", "p75", "p90", "p99"), map(float, boundaries))),
        "max": float(values.max()), "median_participant_median": float(medians),
    }


def comparison_grid(*groups):
    values = np.concatenate([
        np.asarray(values) for group in groups for values in group.values() if values
    ])
    grid = np.quantile(values, np.linspace(0, 1, 257))
    landmarks = np.asarray([0, 1, 5, 33])
    landmarks = landmarks[(landmarks >= values.min()) & (landmarks <= values.max())]
    return np.unique(np.concatenate((grid, landmarks)))


def cdfs(samples, grid):
    return np.asarray([
        np.searchsorted(np.sort(values), grid, side="right") / len(values)
        for _, values in sorted(samples.items()) if values
    ])


def distances(left, right, grid):
    # Integrate the absolute difference of the two empirical CDFs on the shared grid.
    return np.sum(np.abs(left - right)[..., :-1] * np.diff(grid), axis=-1)


def bootstrap_comparison(real, simulated, dev, grid, rng, reps):
    n = min(len(real), len(simulated), len(dev) // 2)
    result = {
        "wasserstein_approx": float(distances(real.mean(axis=0), simulated.mean(axis=0), grid)),
        "matched_participants_per_group": n,
    }
    if n < MIN_PEOPLE:
        return result | {"status": "insufficient_participants"}
    residuals, references = [], []
    for offset in range(0, reps, 64):
        size = min(64, reps - offset)
        left = real[rng.integers(len(real), size=(size, n))].mean(axis=1)
        right = simulated[rng.integers(len(simulated), size=(size, n))].mean(axis=1)
        residuals.extend(distances(left, right, grid))
        # Split development participants into two disjoint random groups on every draw.
        groups = np.vstack([rng.permutation(len(dev))[:2*n] for _ in range(size)])
        first = dev[groups[:, :n]].mean(axis=1)
        second = dev[groups[:, n:]].mean(axis=1)
        references.extend(distances(first, second, grid))
    lower, midpoint, upper = map(float, np.percentile(residuals, (2.5, 50, 97.5)))
    margin = float(np.percentile(references, 95))
    return result | {
        "matched_distance_median": midpoint, "matched_distance_interval_95": [lower, upper],
        "development_real_real_p95": margin,
        "status": "within_development_envelope" if midpoint <= margin else "outside_development_envelope",
    }


def plot_panels(panels, out, title):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not panels:
        return None
    ncols = min(3, len(panels))
    nrows = (len(panels) + ncols - 1) // ncols
    figure, axes = plt.subplots(nrows, ncols, figsize=(4.1*ncols, 2.65*nrows + 0.7), squeeze=False)
    for axis, (name, grid, curves) in zip(axes.flat, panels):
        for label, values in curves.items():
            if len(grid) == 1:
                value = grid[0]
                pad = max(abs(value) * .1, .05)
                axis.step([value - pad, value, value + pad], [0, 1, 1],
                          where="post", label=label, linewidth=1.4)
            else:
                axis.step(grid, values, where="post", label=label, linewidth=1.4)
        if len(grid) == 1:
            axis.set_xticks(grid)
            axis.text(.02, .93, f"All values = {grid[0]:g}", transform=axis.transAxes, va="top", fontsize=8)
        axis.set_title(name.replace("_", " "), fontsize=10)
        axis.set_ylim(-.02, 1.03)
        axis.grid(alpha=.2)
        axis.set_ylabel("Participant-weighted CDF", fontsize=8)
        axis.tick_params(labelsize=8)
    for axis in list(axes.flat)[len(panels):]:
        axis.set_visible(False)
    figure.legend(*axes[0, 0].get_legend_handles_labels(), loc="upper center",
                  bbox_to_anchor=(.5, .95), ncols=3, frameon=False)
    figure.suptitle(title, fontsize=13)
    figure.tight_layout(rect=(0, 0, 1, .9))
    figure.savefig(out, dpi=160)
    plt.close(figure)
    return out.name


def validate(real, generated, development, out=None, external=None, seed=SEED, *, reps=BOOTSTRAPS):
    """Compare real held-out responses, matched synthetic attempts and real development data.

    External timings can use rows with a person and named metric_samples. They are
    reported descriptively because collection tasks and hardware can differ.
    """
    if reps < 1:
        raise ValueError("Validation requires at least one bootstrap replicate")
    real_metrics, real_counts = summarize(real)
    simulated_metrics, simulated_counts = summarize(generated)
    dev_metrics, dev_counts = summarize(development)
    sources = external if isinstance(external, Mapping) else {"external": external} if external else {}
    external_metrics = {name: summarize(rows) for name, rows in sources.items()}
    details, panels = {}, {}
    names = sorted(set(real_metrics) | set(simulated_metrics) | set(dev_metrics))
    for metric in names:
        observed = real_metrics.get(metric, {})
        simulated = simulated_metrics.get(metric, {})
        dev = dev_metrics.get(metric, {})
        reference = {name: metrics.get(metric, {}) for name, (metrics, _) in external_metrics.items()}
        entry = {
            "held_out": distribution(observed), "simulated": distribution(simulated),
            "development": distribution(dev),
            "external": {name: distribution(group) for name, group in reference.items() if group},
        }
        details[metric] = entry
        if not observed or not simulated:
            entry["status"] = "unvalidated_missing_comparable_samples"
            continue
        grid = comparison_grid(observed, simulated, dev, *reference.values())
        obs_cdf, sim_cdf, dev_cdf = cdfs(observed, grid), cdfs(simulated, grid), cdfs(dev, grid)
        entry.update(bootstrap_comparison(obs_cdf, sim_cdf, dev_cdf, grid, metric_rng(seed, metric), reps))
        for name, group in reference.items():
            if group:
                other_cdf = cdfs(group, grid)
                entry["external"][name]["wasserstein_approx_vs_simulated"] = float(
                    distances(other_cdf.mean(axis=0), sim_cdf.mean(axis=0), grid)
                )
        panels[metric] = (metric, grid, {
            "Held-out real": obs_cdf.mean(axis=0), "Simulated": sim_cdf.mean(axis=0),
            **({"Development real": dev_cdf.mean(axis=0)} if len(dev_cdf) else {}),
        })

    artifacts = []
    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        for filename, metrics, title in (
            ("timing-fidelity.png", TIMING_METRICS, "Motor simulation timing fidelity"),
            ("text-fidelity.png", TEXT_METRICS, "Motor simulation text and repair fidelity"),
        ):
            artifact = plot_panels([panels[name] for name in metrics if name in panels], out / filename, title)
            if artifact is not None:
                artifacts.append(artifact)
    return {
        "seed": seed, "resamples": reps, "minimum_matched_participants": MIN_PEOPLE,
        "method": {
            "weighting": "Each subject contributes equal weight within each metric.",
            "distance": "Wasserstein approximated by left-step integration on 257 pooled quantiles plus timing landmarks.",
            "reference": "95th percentile distance between disjoint matched-size development groups.",
            "comparison": "Median matched-size participant bootstrap distance compared with the development reference.",
            "timing": "Printable, paired strokes. Hold and inter-key maximum 5000 ms, signed flight retained. Backspace and non-Shift controls break a transition.",
            "speed": "Submitted characters divided by five and elapsed time from first text/edit press to last text/edit release, including pauses.",
            "active_speed": "Submitted characters divided by five and summed positive text/edit down-to-down gaps of at most 2000 ms.",
            "first_pass": "Subset with recoverable first text. Type and burst metrics require a unique alignment. Duplicate candidates also report the selected tied path without claiming which strike was extra.",
            "bursts": "Two or more first-pass edits with no more than one clean target position between neighboring edits.",
            "repair_episodes": "Contiguous physical Backspace press runs. Reparative intent may be unknown.",
            "repeat_interpretation": "Same-glyph timing in Online English is a proxy, with interpolation and physical repeat mechanism unknown.",
        },
        "coverage": {
            "real": real_counts, "generated": simulated_counts, "development": dev_counts,
            "external": {name: counts for name, (_, counts) in external_metrics.items()},
        },
        "metrics": details, "plots": artifacts,
    }
