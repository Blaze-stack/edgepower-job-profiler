"""SQLite profile history store."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .models import ProfileResult


SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    spec_hash TEXT NOT NULL,
    task_name TEXT NOT NULL,
    task_type TEXT NOT NULL,
    job_name TEXT,
    status TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    cpu_ms INTEGER NOT NULL,
    wall_ms INTEGER NOT NULL,
    memory_mb INTEGER NOT NULL,
    input_bytes INTEGER NOT NULL,
    output_bytes INTEGER NOT NULL,
    requested_json TEXT NOT NULL,
    recommendations_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL,
    violations_json TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    event_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
"""


class ProfileStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def initialise(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(SCHEMA)

    def add_profile(self, result: ProfileResult, event: dict[str, Any]) -> int:
        self.initialise()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO profiles (
                    spec_hash, task_name, task_type, job_name, status, accepted,
                    cpu_ms, wall_ms, memory_mb, input_bytes, output_bytes,
                    requested_json, recommendations_json, warnings_json,
                    violations_json, result_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.spec_hash,
                    result.task_name,
                    result.task_type,
                    result.job_name,
                    result.status,
                    1 if result.accepted else 0,
                    result.estimate.cpu_ms,
                    result.estimate.wall_ms,
                    result.estimate.memory_mb,
                    result.estimate.input_bytes,
                    result.estimate.output_bytes,
                    _compact_json(result.requested.to_public_dict()),
                    _compact_json(result.recommendations),
                    _compact_json(result.warnings),
                    _compact_json(result.violations),
                    _compact_json(result.to_public_dict()),
                ),
            )
            profile_id = int(cursor.lastrowid)
            connection.execute(
                "INSERT INTO events (profile_id, event_type, event_json) VALUES (?, ?, ?)",
                (profile_id, event.get("event", "edgepower.profile"), _compact_json(event)),
            )
            return profile_id

    def iter_events(self, limit: int | None = None) -> list[dict[str, Any]]:
        self.initialise()
        query = "SELECT event_json FROM events ORDER BY id"
        params: tuple[Any, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [json.loads(row[0]) for row in rows]

    def count_profiles(self) -> int:
        self.initialise()
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) FROM profiles").fetchone()
        return int(row[0])

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection


def _compact_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))

