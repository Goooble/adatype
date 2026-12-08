"""Check live practice's corpus coverage and timing evidence on held-out Aalto trials."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from adaptive_practice import MAX_IKI_MS, MIN_TIMING_N
from practice_words import INTENSITIES, WordPool

def main():
    path = Path(__file__).resolve().parents[1] / "data/processed/aalto.jsonl"
    digest = sha256()
    participants = defaultdict(list)
    intervals = Counter()
    holds = []
    for line in path.open("rb"):
        digest.update(line)
        row = json.loads(line)
        if row["split"] not in ("validation", "test") or not row["replay_verified"]:
            continue
        pairs = []
        previous = None
        for key, press, release in row["events"]:
            if len(key) != 1 or not ("a" <= key.lower() <= "z"):
                previous = None
                continue
            if release > press:
                holds.append(release - press)
            if previous:
                pair = previous[0] + key.lower()
                gap = press - previous[1]
                intervals["total"] += 1
                if 0 < gap < 15:
                    intervals["positive_below_15"] += 1
                if gap > 2000:
                    intervals["above_2000"] += 1
                if gap > MAX_IKI_MS:
                    intervals["above_5000"] += 1
                if 0 < gap <= MAX_IKI_MS:
                    pairs.append((pair, gap))
            previous = key.lower(), press
        participants[row["participant"]].append((row["trial"], pairs))
    coverage = Counter()
    pair_counts = Counter()
    for trials in participants.values():
        for _, gaps in trials:
            pair_counts.update(pair for pair, _ in gaps)
        # Evaluate the former three-attempt gate using source section order.
        if len(trials) >= 3:
            coverage["eligible"] += 1
            sample = [item for _, gaps in sorted(trials)[:3] for item in gaps]
            by_pair = defaultdict(list)
            for pair, gap in sample:
                by_pair[pair].append(gap)
            supported = [values for values in by_pair.values() if len(values) >= MIN_TIMING_N]
            if supported:
                coverage["enough_for_one_pair"] += 1
                pooled = median(gap for _, gap in sample)
                coverage["has_25_percent_slower_pair"] += any(median(values) >= 1.25 * pooled for values in supported)

    pool = WordPool("", [])
    feasible = {intensity: sum(pool.targeted("gap:" + pair, intensity) is not None for pair in pair_counts)
                for intensity in INTENSITIES}
    print(json.dumps({"processed_sha256": digest.hexdigest(), "participants": len(participants),
                      "trials": sum(map(len, participants.values())), "gaps": intervals, "hold_samples": len(holds),
                      "hold_median_ms": median(holds), "three_trial_support": coverage,
                      "distinct_pairs": len(pair_counts), "feasible_pairs": feasible}, indent=2))


if __name__ == "__main__":
    main()
