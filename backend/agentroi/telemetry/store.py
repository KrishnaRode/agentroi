"""SQLite event store. (run_id, seq) is the primary key, so an event can never be counted twice."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .events import Event


class EventStore:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, kind TEXT, created_at TEXT, "
                "status TEXT, body TEXT)"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS events (run_id TEXT, seq INTEGER, body TEXT, "
                "PRIMARY KEY (run_id, seq)) WITHOUT ROWID"
            )

    def save_run(self, run_id: str, kind: str, created_at: str, status: str, body: dict[str, Any]) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status, "
                "body=excluded.body",
                (run_id, kind, created_at, status, json.dumps(body, default=str)),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT status, body FROM runs WHERE id=?", (run_id,)).fetchone()
        return {**json.loads(row[1]), "status": row[0]} if row else None

    def list_runs(self, kind: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, body FROM runs WHERE kind=? ORDER BY created_at DESC LIMIT ?", (kind, limit)
            ).fetchall()
        return [{**json.loads(b), "status": s} for s, b in rows]

    def mark_interrupted(self) -> None:
        """A run cannot survive a server restart; say so instead of showing it as still running."""
        with self._lock, self._db:
            self._db.execute("UPDATE runs SET status='interrupted' WHERE status='running'")

    def append(self, event: Event) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO events VALUES (?,?,?)", (event.run_id, event.seq, event.model_dump_json()))

    def events(self, run_id: str, after: int = 0) -> list[Event]:
        with self._lock:
            rows = self._db.execute(
                "SELECT body FROM events WHERE run_id=? AND seq>? ORDER BY seq", (run_id, after)
            ).fetchall()
        return [Event.model_validate_json(r[0]) for r in rows]

    def last_seq(self, run_id: str) -> int:
        with self._lock:
            return self._db.execute("SELECT coalesce(max(seq),0) FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
