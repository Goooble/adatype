"""Exercise the live curriculum with independent, stationary synthetic responses."""
import json
import os
from pathlib import Path
from random import Random
from statistics import mean
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from main import app

KEYS = "asdfjkl"
CHECKPOINTS = (0, 4, 12, 24)
PROFILES = (
    {"a": .55, "s": .75},
    {"j": .55, "k": .75},
    {"d": .65, "f": .70},
    {"l": .65, "k": .70},
    {key: .95 for key in KEYS},
)


def request(client, method, path, payload=None):
    response = client.request(method, path, json=payload)
    response.raise_for_status()
    return response.json()


def estimates(state):
    return {row["key"]: row["estimate"] for row in state["key_evidence"]}


def errors(estimate, labels):
    return mean((estimate[key] - outcome) ** 2 for key, outcome in labels)


def verify(client):
    checkpoints = {point: [] for point in CHECKPOINTS}
    examples = []
    # A demanding pooled comparator knows the simulated population's key marginals.
    population = {key: mean(shape.get(key, .96) for shape in PROFILES) for key in KEYS}
    for shape, differences in enumerate(PROFILES):
        for profile in range(6):
            accuracy = {key: differences.get(key, .96) for key in KEYS}
            practice_random = Random(f"practice-v1:{shape}:{profile}")
            probe_random = Random(f"prediction-v1:{shape}:{profile}")
            labels = [(key, probe_random.random() < accuracy[key]) for key in KEYS for _ in range(128)]
            profile_id = request(client, "POST", "/api/v1/profiles")["id"]
            path = f"/api/v1/profiles/{profile_id}/curriculum"
            state = request(client, "POST", path + "/lesson", {"keys": KEYS, "mode": "practice"})
            cold_start = estimates(state)
            focuses = []
            prior_text = set()
            for attempt in range(max(CHECKPOINTS) + 1):
                if attempt in CHECKPOINTS:
                    evidence = state["key_evidence"]
                    for item in evidence:
                        assert abs(item["estimate"] - (2 + item["correct"]) / (4 + item["opportunities"])) < 1e-9
                    overall = (2 + sum(row["correct"] for row in evidence)) / (
                        4 + sum(row["opportunities"] for row in evidence)
                    )
                    checkpoints[attempt].append({
                        "personalized_brier": errors(estimates(state), labels),
                        "cold_start_brier": errors(cold_start, labels),
                        "same_history_unsegmented_brier": errors(dict.fromkeys(KEYS, overall), labels),
                        "pooled_oracle_brier": errors(population, labels),
                    })
                if attempt == max(CHECKPOINTS):
                    break
                lesson = state["lesson"]
                assert lesson["reason"] and set(lesson["text"]) <= set(KEYS + " ")
                focuses.append(lesson["focus"])
                prior_text.add(lesson["text"])
                text = "".join(char if char == " " or practice_random.random() < accuracy[char] else "?"
                               for char in lesson["text"])
                state = request(client, "POST", path + "/attempt",
                                {"lesson_id": lesson["id"], "text": text})["state"]
                state = request(client, "POST", path + "/lesson", {"keys": KEYS, "mode": "practice"})

            before = estimates(state)
            probe = request(client, "POST", path + "/lesson", {"keys": KEYS, "mode": "probe"})["lesson"]
            assert probe["text"] not in prior_text and probe["mode"] == "probe"
            checked = request(client, "POST", path + "/attempt",
                              {"lesson_id": probe["id"], "text": probe["text"]})
            assert estimates(checked["state"]) == before, "Transfer responses must stay outside training"
            assert checked["state"]["probes"] == 1
            if profile == 0:
                examples.append({"scenario": shape, "known_accuracy": accuracy, "practice_focuses": focuses,
                                 "final_estimates": before})
    return {
        "synthetic_profiles": len(PROFILES) * 6,
        "matched_outcomes_per_profile": 128 * len(KEYS),
        "calibration": {point: {name: mean(sample[name] for sample in scores) for name in scores[0]}
                        for point, scores in checkpoints.items()},
        "examples": examples,
    }


if __name__ == "__main__":
    lesson_ids = Random("curriculum-validation-v1")
    with TemporaryDirectory() as folder, patch.dict(os.environ, {"ADATYPE_DB": str(Path(folder) / "check.sqlite3")}):
        with patch("curriculum.uuid4", side_effect=lambda: UUID(int=lesson_ids.getrandbits(128), version=4)), TestClient(app) as client:
            print(json.dumps(verify(client), indent=2))
