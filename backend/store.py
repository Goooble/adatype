"""SQLite storage for local profiles and idempotent attempt submissions."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS attempts (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (profile_id, id)
);
CREATE INDEX IF NOT EXISTS attempts_profile ON attempts(profile_id);
CREATE TABLE IF NOT EXISTS issued_exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    payload TEXT NOT NULL,
    attempt_id TEXT
);
CREATE INDEX IF NOT EXISTS issued_exercises_profile ON issued_exercises(profile_id);
CREATE TABLE IF NOT EXISTS adaptive_models (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bounce_profiles (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bounce_attempts (
    profile_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    trace TEXT NOT NULL,
    observations TEXT NOT NULL,
    PRIMARY KEY (profile_id, attempt_id),
    FOREIGN KEY (profile_id, attempt_id) REFERENCES attempts(profile_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS feedback (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    original TEXT NOT NULL,
    replacement TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    PRIMARY KEY (profile_id, id)
);
CREATE TABLE IF NOT EXISTS corrector_profiles (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
"""


@contextmanager
def database():
    default = Path(__file__).with_name("adatype.sqlite3")
    connection = sqlite3.connect(os.environ.get("ADATYPE_DB", default))
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        with connection:
            yield connection
    finally:
        connection.close()


def history(connection, profile, limit=60):
    return [json.loads(row["payload"]) | {"attempt_id": row["id"]} for row in connection.execute(
        "SELECT id, payload FROM attempts WHERE profile_id = ? ORDER BY rowid DESC LIMIT ?",
        (profile, limit),
    )]


GENERATED_ID_START = 1_000_000
MAX_EXERCISE_ID = 2**53 - 1


def issue_exercise(connection, profile, prompt):
    cursor = connection.execute(
        "INSERT INTO issued_exercises(profile_id, payload) VALUES (?, ?)",
        (profile, json.dumps(prompt)),
    )
    return GENERATED_ID_START + cursor.lastrowid


def issued_exercise(connection, profile, exercise_id):
    row = connection.execute(
        "SELECT payload, attempt_id FROM issued_exercises WHERE profile_id = ? AND id = ?",
        (profile, exercise_id - GENERATED_ID_START),
    ).fetchone()
    return (json.loads(row["payload"]), row["attempt_id"]) if row else (None, None)


def claim_exercise(connection, profile, exercise_id, attempt_id):
    connection.execute("UPDATE issued_exercises SET attempt_id = ? WHERE profile_id = ? AND id = ?",
                       (attempt_id, profile, exercise_id - GENERATED_ID_START))


def adaptive_model(connection, profile):
    row = connection.execute("SELECT payload FROM adaptive_models WHERE profile_id = ?", (profile,)).fetchone()
    return json.loads(row["payload"]) if row else None


def save_adaptive_model(connection, profile, model):
    connection.execute("INSERT INTO adaptive_models VALUES (?, ?) "
                       "ON CONFLICT(profile_id) DO UPDATE SET payload = excluded.payload",
                       (profile, json.dumps(model)))
