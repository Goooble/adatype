from collections import Counter
import json
from time import time_ns
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from curriculum import curriculum_state, record_lesson, request_lesson
from explanation import correction_explanation, exercise_explanation, live_selection_history
from phrases import PRACTICE_PHRASES
from practice import practice_stats, recommend
from simulator import profiles, simulate
from store import database, history
from typing_model import align, correction, metrics, research_artifacts, summarize

app = FastAPI(title="AdaType API")
PROFILE = "/api/v1/profiles"
Word = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{1,24}$")]


class Event(BaseModel):
    kind: Literal["down", "up", "edit", "boundary"]
    key: str = Field(max_length=32)
    ms: float = Field(ge=0, le=86_400_000, allow_inf_nan=False)
    repeat: bool = False


class Attempt(BaseModel):
    id: UUID
    phrase_id: int = Field(ge=0, lt=len(PRACTICE_PHRASES))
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

    @model_validator(mode="after")
    def ordered_events(self):
        if any(a.ms > b.ms for a, b in zip(self.events, self.events[1:])):
            raise ValueError("Event timestamps must be monotonic")
        return self


class CurriculumRequest(BaseModel):
    keys: str = Field(min_length=1, max_length=80)
    mode: Literal["practice", "probe"] = "practice"

    @model_validator(mode="after")
    def reachable_letters(self):
        keys = "".join(self.keys.split()).lower()
        if not keys or any(key not in "abcdefghijklmnopqrstuvwxyz" for key in keys):
            raise ValueError("Choose reachable letters from A to Z")
        self.keys = "".join(sorted(set(keys)))
        if self.mode == "probe" and len(self.keys) < 2:
            raise ValueError("Choose at least two letters for a new-sequence check")
        return self


class CurriculumAttempt(BaseModel):
    lesson_id: UUID
    text: str = Field(default="", max_length=240)
    skipped: bool = False

    @model_validator(mode="after")
    def actual_attempt(self):
        if not self.skipped and not self.text.strip():
            raise ValueError("Type part of the drill or choose Skip")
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
    return {"id": profile}


@app.delete(PROFILE + "/{profile}", status_code=204)
def delete_profile(profile: UUID):
    with database() as connection:
        connection.execute("DELETE FROM profiles WHERE id = ?", (str(profile),))
    return Response(status_code=204)


@app.get(PROFILE + "/{profile}/curriculum")
def get_curriculum(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        return curriculum_state(connection, str(profile))


@app.post(PROFILE + "/{profile}/curriculum/lesson")
def next_curriculum_lesson(profile: UUID, request: CurriculumRequest):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, str(profile))
        try:
            return request_lesson(connection, str(profile), request.keys, request.mode)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error


@app.post(PROFILE + "/{profile}/curriculum/attempt")
def submit_curriculum_attempt(profile: UUID, attempt: CurriculumAttempt):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, str(profile))
        report = record_lesson(connection, str(profile), str(attempt.lesson_id), attempt.text, attempt.skipped)
        if report is None:
            raise HTTPException(404, "Curriculum lesson not found")
        return report


@app.get(PROFILE + "/{profile}/exercise")
def exercise(profile: UUID, strategy: Literal["fixed", "weak", "adaptive"] = "adaptive",
             avoid: Annotated[str, StringConstraints(pattern=r"^[a-z]{0,26}$")] = "",
             skip: int = -1):
    with database() as connection:
        require_profile(connection, str(profile))
        rows = history(connection, str(profile))
    recommendation = recommend(live_selection_history(rows, strategy), strategy, avoid, skip)
    if recommendation is None:
        raise HTTPException(422, "No practice prompt fits these key preferences")
    return recommendation | {"explanation": exercise_explanation(recommendation, rows, strategy)}


@app.post(PROFILE + "/{profile}/attempts")
def submit_attempt(profile: UUID, attempt: Attempt):
    profile_id = str(profile)
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, profile_id)
        existing = connection.execute("SELECT payload FROM attempts WHERE profile_id = ? AND id = ?",
                                      (profile_id, str(attempt.id))).fetchone()
        if existing:
            return json.loads(existing["payload"])["metrics"]
        target = PRACTICE_PHRASES[attempt.phrase_id]
        events = [event.model_dump() for event in attempt.events]
        boundaries = {event["key"] for event in events if event["kind"] == "boundary"}
        if "paste" in boundaries:
            raise HTTPException(422, "Pasted attempts cannot be saved to practice history")
        result = metrics(target, attempt.final, attempt.elapsed_ms, attempt.manual_corrections)
        if "composition" in boundaries:
            correction_stats = summarize("", "", events)
        else:
            # The score uses the full phrase, but the correction model learns only attempted text.
            _, attempted = align(target, attempt.raw, prefix=True)
            correction_stats = summarize("".join(expected for expected, _ in attempted), attempt.raw, events)
        payload = {
            "phrase_id": attempt.phrase_id, "assisted": attempt.assisted,
            "timing_method": attempt.timing_method,
            "completion": attempt.completion,
            "finished_at_ms": attempt.finished_at_ms if attempt.finished_at_ms is not None else time_ns() // 1_000_000,
            "metrics": result, "stats": correction_stats,
            "practice": practice_stats(target, attempt.raw, events, attempt.manual_corrections,
                                       attempt.assistance_actions),
        }
        connection.execute("INSERT INTO attempts VALUES (?, ?, ?)",
                           (profile_id, str(attempt.id), json.dumps(payload)))
    return result


@app.get(PROFILE + "/{profile}/progress")
def progress(profile: UUID):
    with database() as connection:
        require_profile(connection, str(profile))
        rows = history(connection, str(profile), 200)
    return [{"attempt_id": row["attempt_id"], "assisted": row["assisted"],
             "timing_method": row.get("timing_method"), "completion": row.get("completion"),
             "finished_at_ms": row.get("finished_at_ms"), **row["metrics"]} for row in reversed(rows)]


@app.post(PROFILE + "/{profile}/correction")
def suggest(profile: UUID, request: CorrectionRequest):
    profile_id = str(profile)
    learned = Counter()
    with database() as connection:
        require_profile(connection, profile_id)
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
    return correction_proposal(request)


def correction_proposal(request: CorrectionRequest, learned=None):
    artifacts = research_artifacts()
    proposal = correction(request.word, request.previous, learned,
                          language=artifacts.get("language"), population=artifacts.get("edits"))
    if not proposal or proposal["margin"] < artifacts.get("margin", .18):
        return None
    return proposal | {"explanation": correction_explanation(
        request.word, request.previous, proposal, learned, artifacts,
    )}


@app.put(PROFILE + "/{profile}/feedback", status_code=204)
def feedback(profile: UUID, observation: Feedback):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_profile(connection, str(profile))
        connection.execute(
            "INSERT INTO feedback VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(profile_id, id) DO UPDATE SET accepted = excluded.accepted",
            (str(profile), str(observation.id), observation.original.lower(),
             observation.replacement.lower(), int(observation.accepted)),
        )
    return Response(status_code=204)
