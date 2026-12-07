"""Persistent SQLite store for events, audit logs, sessions, and IPO drafts.

Designed behind a clean StoreBackend interface so Postgres/Kafka can be swapped in later.
"""
from contextlib import contextmanager
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Protocol


class StoreBackend(Protocol):
    def append_event(self, topic: str, payload: dict) -> dict: ...
    def recent_events(self, limit: int = 30) -> list[dict]: ...
    def active_campaigns(self, hours: int = 24) -> list[dict]: ...
    def append_audit(self, module: str, event: str, payload: dict) -> dict: ...
    def audit_count(self) -> int: ...
    def get_chat_history(self, sid: str) -> list[str]: ...
    def save_chat_history(self, sid: str, history: list[str]) -> None: ...
    def get_voice_session(self, sid: str) -> dict | None: ...
    def save_voice_session(self, sid: str, session: dict) -> None: ...
    def delete_voice_session(self, sid: str) -> None: ...
    def save_ipo_draft(self, nid: str, draft: dict) -> None: ...
    def get_ipo_draft(self, nid: str) -> dict | None: ...
    def list_ipo_drafts(self) -> list[dict]: ...
    def clear_all(self) -> None: ...


class SQLiteStore:
    """Thread-safe SQLite implementation of StoreBackend."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._init_db()

    @contextmanager
    def _connect(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    topic TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_topic_ts ON events(topic, ts);
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    module TEXT NOT NULL,
                    event TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    sid TEXT PRIMARY KEY,
                    history_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS voice_sessions (
                    sid TEXT PRIMARY KEY,
                    session_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ipo_drafts (
                    nid TEXT PRIMARY KEY,
                    company TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    draft_json TEXT NOT NULL
                );
                """
            )

    def append_event(self, topic: str, payload: dict) -> dict:
        ts = time.time()
        rec = {"ts": ts, "topic": topic, **payload}
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO events (ts, topic, payload_json) VALUES (?, ?, ?)",
                (ts, topic, json.dumps(payload, default=str)),
            )
        return rec

    def recent_events(self, limit: int = 30) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT ts, topic, payload_json FROM events ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            payload = json.loads(r["payload_json"])
            out.append({"ts": r["ts"], "topic": r["topic"], **payload})
        return out

    def active_campaigns(self, hours: int = 24) -> list[dict]:
        cut = time.time() - hours * 3600
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT ts, topic, payload_json FROM events WHERE topic = ? AND ts > ? ORDER BY id ASC",
                ("threat.phishing_domain_detected", cut),
            ).fetchall()
        out = []
        for r in rows:
            payload = json.loads(r["payload_json"])
            out.append({"ts": r["ts"], "topic": r["topic"], **payload})
        return out

    def append_audit(self, module: str, event: str, payload: dict) -> dict:
        ts = time.time()
        rec = {"ts": ts, "module": module, "event": event, **payload}
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_log (ts, module, event, payload_json) VALUES (?, ?, ?, ?)",
                (ts, module, event, json.dumps(payload, default=str)),
            )
        return rec

    def audit_count(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()
        return int(row["n"]) if row else 0

    def get_chat_history(self, sid: str) -> list[str]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT history_json FROM chat_sessions WHERE sid = ?", (sid,)).fetchone()
        return json.loads(row["history_json"]) if row else []

    def save_chat_history(self, sid: str, history: list[str]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO chat_sessions (sid, history_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sid) DO UPDATE SET history_json = excluded.history_json, updated_at = excluded.updated_at",
                (sid, json.dumps(history[-40:], default=str), time.time()),
            )

    def get_voice_session(self, sid: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT session_json FROM voice_sessions WHERE sid = ?", (sid,)).fetchone()
        return json.loads(row["session_json"]) if row else None

    def save_voice_session(self, sid: str, session: dict) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO voice_sessions (sid, session_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sid) DO UPDATE SET session_json = excluded.session_json, updated_at = excluded.updated_at",
                (sid, json.dumps(session, default=str), time.time()),
            )

    def delete_voice_session(self, sid: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM voice_sessions WHERE sid = ?", (sid,))

    def save_ipo_draft(self, nid: str, draft: dict) -> None:
        company = str((draft.get("extracted") or {}).get("company") or "Untitled")
        status = str(draft.get("status") or "Draft")
        created_at = float(draft.get("created_at") or time.time())
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO ipo_drafts (nid, company, status, created_at, draft_json) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(nid) DO UPDATE SET company = excluded.company, status = excluded.status, draft_json = excluded.draft_json",
                (nid, company, status, created_at, json.dumps(draft, default=str)),
            )

    def get_ipo_draft(self, nid: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT draft_json FROM ipo_drafts WHERE nid = ?", (nid,)).fetchone()
        return json.loads(row["draft_json"]) if row else None

    def list_ipo_drafts(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT nid, company, status, created_at FROM ipo_drafts ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "id": r["nid"],
                "company": r["company"],
                "status": r["status"],
                "created_at": r["created_at"],
                "docx": f"/files/{r['nid']}.docx",
                "xlsx": f"/files/{r['nid']}.xlsx",
            }
            for r in rows
        ]

    def clear_all(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                "DELETE FROM events; DELETE FROM audit_log; DELETE FROM chat_sessions; "
                "DELETE FROM voice_sessions; DELETE FROM ipo_drafts;"
            )


def create_store(root: Path) -> SQLiteStore:
    default_path = root / "outputs" / "aegis.db"
    db_path = Path(os.getenv("AEGIS_DB_PATH") or default_path)
    return SQLiteStore(db_path)
