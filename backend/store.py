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
CREATE TABLE IF NOT EXISTS feedback (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    original TEXT NOT NULL,
    replacement TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    PRIMARY KEY (profile_id, id)
);
CREATE TABLE IF NOT EXISTS curriculum_lessons (
    id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    keys TEXT NOT NULL,
    mode TEXT NOT NULL,
    stage TEXT NOT NULL,
    focus TEXT NOT NULL,
    reason TEXT NOT NULL,
    prompt TEXT NOT NULL,
    result TEXT,
    evidence TEXT
);
CREATE INDEX IF NOT EXISTS curriculum_track ON curriculum_lessons(profile_id, keys, mode);
CREATE UNIQUE INDEX IF NOT EXISTS curriculum_pending ON curriculum_lessons(profile_id, keys, mode)
    WHERE result IS NULL;
CREATE TABLE IF NOT EXISTS curriculum_state (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
    keys TEXT NOT NULL,
    active_lesson_id TEXT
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
