from collections import Counter
from functools import lru_cache
import json
from threading import Thread
from time import time_ns
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

import adaptive_practice
import bounce
import learned_corrector
from phrases import PRACTICE_PHRASES
from practice import practice_stats
from practice_words import OFFLINE_PROMPTS
from simulator import demo_bounce_attempts, profiles, simulate
from store import (
    GENERATED_ID_START, MAX_EXERCISE_ID, adaptive_model, claim_exercise, database, history,
    issue_exercise, issued_exercise, save_adaptive_model,
)
from typing_model import align, correction, metrics, research_artifacts, summarize

app = FastAPI(title="AdaType API")
PROFILE = "/api/v1/profiles"
Word = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{1,24}$")]
DEMO_BOUNCE_PHRASE_ID = 8


class Event(BaseModel):
    kind: Literal["down", "up", "edit", "boundary"]
    key: str = Field(max_length=32)
    ms: float = Field(ge=0, le=86_400_000, allow_inf_nan=False)
    repeat: bool = False


class PhysicalEdit(BaseModel):
    start: int = Field(ge=0, le=480)
    removed: str = Field(max_length=480)
    inserted: str = Field(max_length=480)
    after: str = Field(max_length=480)


class PhysicalEvent(Event):
    code: str | None = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9]+$")
    eligible: bool = False
    decision: Literal["accepted", "bounce", "held"] | None = None
    threshold_ms: int | None = Field(default=None, ge=0, le=1000)
    at_end: bool = False
    edit: PhysicalEdit | None = None

    @model_validator(mode="after")
    def valid_physical_event(self):
        if self.kind == "edit" and self.edit is None:
            raise ValueError("Physical edit details are required")
        if self.eligible and (not self.code or len(self.key) != 1):
            raise ValueError("Eligible physical keys must identify a printable stroke")
        if self.decision == "bounce" and (self.kind != "down" or not self.eligible or self.repeat):
            raise ValueError("Bounce Keys requires a separate printable keypress")
        return self


class BounceTrace(BaseModel):
    version: Literal[1]
    session_id: UUID
    generation: int = Field(default=0, ge=0)
    events: list[PhysicalEvent] = Field(max_length=4000)
    truncated: bool = False

    @model_validator(mode="after")
    def ordered_events(self):
        if any(a.ms > b.ms for a, b in zip(self.events, self.events[1:])):
            raise ValueError("Physical event timestamps must be monotonic")
        return self


class BounceSettings(BaseModel):
    action: Literal["enable", "disable", "reset", "recalibrate"]


class Attempt(BaseModel):
    id: UUID
    phrase_id: int = Field(ge=0, le=MAX_EXERCISE_ID)
    raw: str = Field(max_length=240)
    final: str = Field(max_length=240)
    elapsed_ms: float = Field(ge=1, le=86_400_000, allow_inf_nan=False)
    manual_corrections: int = Field(ge=0, le=100_000)
    assistance_actions: int = Field(default=0, ge=0, le=100_000)
    assisted: bool
    timing_method: Literal["first_input"] | None = None
    completion: Literal["automatic", "manual"] | None = None
    finished_at_ms: int | None = Field(default=None, ge=0, le=8_640_000_000_000_000)
    events: list[Event] = Field(default_factory=list, max_length=4000)
    bounce_trace: BounceTrace | None = None

    @model_validator(mode="after")
    def ordered_events(self):
        if any(a.ms > b.ms for a, b in zip(self.events, self.events[1:])):
            raise ValueError("Event timestamps must be monotonic")
        return self


class CorrectionRequest(BaseModel):
    word: Word
    previous: Word | Literal[""] = ""


class Feedback(BaseModel):
    id: UUID
    original: Word
    replacement: Word
    accepted: bool


def require_profile(connection, profile_id):
    if not connection.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_id,)).fetchone():
        raise HTTPException(404, "Profile not found")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post(PROFILE, status_code=201)
def create_profile(demo: bool = False):
    profile = str(uuid4())
    with database() as connection:
        connection.execute("INSERT INTO profiles VALUES (?)", (profile,))
        if demo:
            synthetic = profiles(42, 8)[-1]
            samples = []
            for index, target in enumerate(PRACTICE_PHRASES[:4]):
                trial = simulate(target, synthetic, index)
                typed = trial["typed"]
                samples.append((profile, str(uuid4()), json.dumps({
                    "phrase_id": index,
                    "assisted": False,
                    "timing_method": "simulated",
                    "metrics": metrics(target, typed, trial["elapsed_ms"], 0),
                    "stats": summarize(target, typed, trial["events"]),
                    "practice": practice_stats(target, typed, trial["events"], 0),
                })))
            connection.executemany("INSERT INTO attempts VALUES (?, ?, ?)", samples)
            seed_demo_bounce(connection, profile)
    return {"id": profile}


@app.delete(PROFILE + "/{profile}", status_code=204)
def delete_profile(profile: UUID):
    with database() as connection:
        connection.execute("DELETE FROM profiles WHERE id = ?", (str(profile),))
    return Response(status_code=204)


@app.post(PROFILE + "/{profile}/exercise")
def exercise(profile: UUID, avoid: Annotated[str, StringConstraints(pattern=r"^[a-z]{0,26}$")] = "",
             skip: Annotated[int, Query(ge=-1, le=MAX_EXERCISE_ID)] = -1):
    profile_id = str(profile)
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, profile_id)
        skipped, _ = issued_exercise(connection, profile_id, skip)
        skipped_text = skipped["text"] if skipped else (
            PRACTICE_PHRASES[skip] if 0 <= skip < len(PRACTICE_PHRASES) else OFFLINE_PROMPTS.get(skip, "")
        )
        model = adaptive_model(connection, profile_id) or adaptive_practice.new_model()
        rows = history(connection, profile_id)
        demo = any(row.get("timing_method") == "simulated" for row in rows)
        prompt = adaptive_practice.choose(
            rows, model, avoid, skipped_text, demo_evidence=demo_adaptive_evidence() if demo else (),
        )
        if prompt is None:
            raise HTTPException(422, "No practice prompt fits these key preferences")
        exercise_id = issue_exercise(connection, profile_id, prompt)
    return {"id": exercise_id, **{key: prompt[key] for key in ("text", "reason", "estimated_seconds", "explanation")}}


@app.get(PROFILE + "/bounce-keys/defaults")
def bounce_defaults():
    return bounce.snapshot(bounce.new_state())


@app.get(PROFILE + "/{profile}/bounce-keys")
def bounce_settings(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        return bounce.snapshot(bounce.load_state(connection, str(profile)))


@app.put(PROFILE + "/{profile}/bounce-keys")
def change_bounce_settings(profile: UUID, settings: BounceSettings):
    profile_id = str(profile)
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, profile_id)
        state = bounce.load_state(connection, profile_id)
        if settings.action == "recalibrate":
            bounce.check_profile(connection, profile_id, state)
        else:
            if settings.action == "reset":
                connection.execute("DELETE FROM bounce_attempts WHERE profile_id = ?", (profile_id,))
                state = bounce.new_state() | {"enabled": state["enabled"], "generation": state["generation"] + 1}
            else:
                state["enabled"] = settings.action == "enable"
            bounce.save_state(connection, profile_id, state)
        return bounce.snapshot(state)


@app.post(PROFILE + "/{profile}/attempts")
def submit_attempt(profile: UUID, attempt: Attempt):
    profile_id = str(profile)
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, profile_id)
        attempt_id = str(attempt.id)
        existing = connection.execute("SELECT payload FROM attempts WHERE profile_id = ? AND id = ?",
                                      (profile_id, attempt_id)).fetchone()
        if existing:
            payload = json.loads(existing["payload"])
            result = payload["metrics"]
            if payload.get("bounce"):
                result["bounce"] = bounce.snapshot(bounce.load_state(connection, profile_id))
            return result
        return store_attempt(connection, profile_id, attempt)


def store_attempt(connection, profile_id, attempt, *, simulated=False):
    attempt_id = str(attempt.id)
    issued = None
    if attempt.phrase_id >= GENERATED_ID_START:
        issued, claimed_by = issued_exercise(connection, profile_id, attempt.phrase_id)
        if issued is None:
            raise HTTPException(404, "Practice prompt not found")
        if claimed_by is not None:
            raise HTTPException(409, "Practice prompt already completed")
        target = issued["text"]
        claim_exercise(connection, profile_id, attempt.phrase_id, attempt_id)
    elif attempt.phrase_id in OFFLINE_PROMPTS:
        target = OFFLINE_PROMPTS[attempt.phrase_id]
    elif attempt.phrase_id < len(PRACTICE_PHRASES):
        target = PRACTICE_PHRASES[attempt.phrase_id]
    else:
        raise HTTPException(422, "Unknown legacy phrase ID")
    events = [event.model_dump() for event in attempt.events]
    result = metrics(target, attempt.final, attempt.elapsed_ms, attempt.manual_corrections)
    learn_from_text = not any(event["kind"] == "boundary" and event["key"] in {"paste", "composition"}
                              for event in events)
    payload = {
        "phrase_id": attempt.phrase_id, "assisted": attempt.assisted,
        "timing_method": "simulated" if simulated else attempt.timing_method,
        "completion": attempt.completion,
        "finished_at_ms": None if simulated else (
            attempt.finished_at_ms if attempt.finished_at_ms is not None else time_ns() // 1_000_000
        ),
        "metrics": result, "stats": summarize(target if learn_from_text else "", attempt.raw if learn_from_text else "", events),
        "practice": practice_stats(target, attempt.raw, events, attempt.manual_corrections,
                                   attempt.assistance_actions),
    }
    trace = attempt.bounce_trace.model_dump(mode="json") if attempt.bounce_trace is not None else None
    if issued is not None:
        payload["issued"] = {key: value for key, value in issued.items()
                             if key in {"text", "target", "intensity", "practice_words"}}
    if trace is not None:
        payload["bounce"] = True
        if learn_from_text and not simulated:
            evidence, reward = adaptive_practice.evidence_and_reward(target, trace, issued, attempt.completion)
            if evidence:
                payload["adaptive_evidence"] = evidence
            if reward is not None:
                model = adaptive_model(connection, profile_id) or adaptive_practice.new_model()
                adaptive_practice.update(model, issued["x"], reward["value"])
                save_adaptive_model(connection, profile_id, model)
                payload["adaptive_reward"] = reward
    connection.execute("INSERT INTO attempts VALUES (?, ?, ?)",
                       (profile_id, attempt_id, json.dumps(payload)))
    if learn_from_text and not simulated and learned_corrector.ready():
        state = learned_corrector.load_state(connection, profile_id)
        learned_corrector.learn_from_attempt(state, target, attempt.raw)
        learned_corrector.save_state(connection, profile_id, state)
    if trace is not None:
        result["bounce"] = bounce.record_attempt(
            connection, profile_id, attempt_id, attempt.phrase_id, target, trace,
        )
    return result


@lru_cache(maxsize=1)
def demo_adaptive_evidence():
    # Replay the same samples already shown in demo history and Bounce Keys.
    target = PRACTICE_PHRASES[DEMO_BOUNCE_PHRASE_ID]
    evidence = []
    for _, _, _, events in demo_bounce_attempts(target):
        measured, _ = adaptive_practice.evidence_and_reward(
            target, {"events": events, "truncated": False}, None, "automatic",
        )
        if measured is not None:
            evidence.append(measured)
    return tuple(evidence)


def seed_demo_bounce(connection, profile_id):
    # This prompt contains intentional TT, LL and OO and isolated T, L and R.
    phrase_id = DEMO_BOUNCE_PHRASE_ID
    session = uuid4()
    for typed, duration, events, trace in demo_bounce_attempts(PRACTICE_PHRASES[phrase_id]):
        store_attempt(connection, profile_id, Attempt(
            id=uuid4(), phrase_id=phrase_id, raw=typed, final=typed, elapsed_ms=duration,
            manual_corrections=0, assisted=False,
            bounce_trace={"version": 1, "session_id": session, "events": trace}, events=events,
        ), simulated=True)
    state = bounce.load_state(connection, profile_id)
    state["enabled"] = True
    bounce.save_state(connection, profile_id, state)


@app.get(PROFILE + "/{profile}/progress")
def progress(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        rows = history(connection, str(profile), 200)
    return [{"attempt_id": row["attempt_id"], "assisted": row["assisted"],
             "timing_method": row.get("timing_method"), "completion": row.get("completion"),
             "finished_at_ms": row.get("finished_at_ms"), **row["metrics"]} for row in reversed(rows)]


@app.get(PROFILE + "/{profile}/typing-features")
def typing_features(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        rows = history(connection, str(profile))
    return adaptive_practice.feature_summary(rows)


@app.post(PROFILE + "/{profile}/correction")
def suggest(profile: UUID, request: CorrectionRequest):
    profile_id = str(profile)
    learned = Counter()
    with database() as connection:
        require_profile(connection, profile_id)
        if learned_corrector.ready():
            state = learned_corrector.load_state(connection, profile_id)
            return learned_corrector.propose(request.word, request.previous, state)
        for row in history(connection, profile_id):
            for expected, observed, count in row["stats"]["edits"]:
                learned[expected, observed] += count
        for feedback in connection.execute(
            "SELECT original, replacement, accepted FROM feedback WHERE profile_id = ? ORDER BY rowid DESC LIMIT 60",
            (profile_id,),
        ):
            _, edits = align(feedback["replacement"], feedback["original"])
            for expected, observed in edits:
                if expected != observed:
                    learned[expected, observed] += 1 if feedback["accepted"] else -1
    return correction_proposal(request, +learned)


@app.post(PROFILE + "/correction")
def suggest_for_guest(request: CorrectionRequest):
    if learned_corrector.ready():
        return learned_corrector.propose(request.word, request.previous)
    return correction_proposal(request)


def correction_proposal(request: CorrectionRequest, learned=None):
    artifacts = research_artifacts()
    proposal = correction(request.word, request.previous, learned,
                          language=artifacts.get("language"), population=artifacts.get("edits"))
    if proposal:
        margin = artifacts.get("margin", .18)
        if proposal["margin"] < margin:
            return None
    return proposal


@app.put(PROFILE + "/{profile}/feedback", status_code=204)
def feedback(profile: UUID, observation: Feedback):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, str(profile))
        earlier = connection.execute("SELECT accepted FROM feedback WHERE profile_id = ? AND id = ?",
                                     (str(profile), str(observation.id))).fetchone()
        connection.execute(
            "INSERT INTO feedback VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(profile_id, id) DO UPDATE SET accepted = excluded.accepted",
            (str(profile), str(observation.id), observation.original.lower(),
             observation.replacement.lower(), int(observation.accepted)),
        )
        if learned_corrector.ready() and (earlier is None or bool(earlier["accepted"]) != observation.accepted):
            state = learned_corrector.load_state(connection, str(profile))
            original, replacement = observation.original.lower(), observation.replacement.lower()
            if observation.accepted:
                learned_corrector.learn(state, original, replacement)
            else:
                learned_corrector.learn(state, original, original, rejected=replacement)
            learned_corrector.save_state(connection, str(profile), state)
    return Response(status_code=204)


@app.get(PROFILE + "/{profile}/corrector")
def corrector_summary(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        return learned_corrector.summary(learned_corrector.load_state(connection, str(profile)))


@app.delete(PROFILE + "/{profile}/corrector", status_code=204)
def reset_corrector(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        connection.execute("DELETE FROM corrector_profiles WHERE profile_id = ?", (str(profile),))
    return Response(status_code=204)


if learned_corrector.ready():
    Thread(target=learned_corrector.warm, daemon=True).start()
