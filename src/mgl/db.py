"""SQLite-backed record store and append-only audit log (M9).

ChromaDB metadata only supports flat scalar values, so full record state
(obligations, exposure history, etc.) lives here as the source of truth;
store.py's Chroma collection is purely the vector index keyed by the same
record id.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from . import clock
from .config import settings
from .models import MemoryRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    purpose TEXT NOT NULL,
    content TEXT,
    base_sensitivity REAL NOT NULL,
    obligations TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_accessed_at REAL NOT NULL,
    access_count INTEGER NOT NULL,
    exposure_events TEXT NOT NULL,
    risk_score REAL NOT NULL,
    utility_score REAL NOT NULL,
    action TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    record_id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    risk_score REAL,
    utility_score REAL,
    action TEXT,
    component TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: str | None = None):
        self.path = path or settings.sqlite_path
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI (and most WSGI/ASGI servers) run sync request handlers in
        # a worker thread pool, so a connection created at import time will
        # otherwise be used from a different thread than the one that
        # created it. check_same_thread=False plus our own lock makes this
        # instance safe to share across those worker threads.
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def upsert_record(self, record: MemoryRecord) -> None:
        row = record.to_row()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO records (id, tenant_id, role, purpose, content, base_sensitivity,
                    obligations, created_at, last_accessed_at, access_count, exposure_events,
                    risk_score, utility_score, action, deleted)
                VALUES (:id, :tenant_id, :role, :purpose, :content, :base_sensitivity,
                    :obligations, :created_at, :last_accessed_at, :access_count, :exposure_events,
                    :risk_score, :utility_score, :action, 0)
                ON CONFLICT(id) DO UPDATE SET
                    content=excluded.content, base_sensitivity=excluded.base_sensitivity,
                    obligations=excluded.obligations, last_accessed_at=excluded.last_accessed_at,
                    access_count=excluded.access_count, exposure_events=excluded.exposure_events,
                    risk_score=excluded.risk_score, utility_score=excluded.utility_score,
                    action=excluded.action, deleted=0
                """,
                {
                    **row,
                    "obligations": json.dumps(row["obligations"]),
                    "exposure_events": json.dumps(row["exposure_events"]),
                },
            )
            self._conn.commit()

    def mark_deleted(self, record_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE records SET deleted=1, content=NULL WHERE id=?", (record_id,))
            self._conn.commit()

    def get(self, record_id: str) -> MemoryRecord | None:
        with self._lock:
            cur = self._conn.execute("SELECT * FROM records WHERE id=? AND deleted=0", (record_id,))
            row = cur.fetchone()
        return self._row_to_record(row) if row else None

    def all_active(self, tenant_id: str | None = None) -> list[MemoryRecord]:
        with self._lock:
            if tenant_id:
                cur = self._conn.execute(
                    "SELECT * FROM records WHERE deleted=0 AND tenant_id=?", (tenant_id,)
                )
            else:
                cur = self._conn.execute("SELECT * FROM records WHERE deleted=0")
            rows = cur.fetchall()
        return [self._row_to_record(r) for r in rows]

    def max_access_count(self, tenant_id: str | None = None) -> int:
        with self._lock:
            if tenant_id:
                cur = self._conn.execute(
                    "SELECT MAX(access_count) AS m FROM records WHERE deleted=0 AND tenant_id=?",
                    (tenant_id,),
                )
            else:
                cur = self._conn.execute("SELECT MAX(access_count) AS m FROM records WHERE deleted=0")
            val = cur.fetchone()["m"]
        return int(val) if val is not None else 0

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> MemoryRecord:
        d = dict(row)
        d["obligations"] = json.loads(d["obligations"])
        d["exposure_events"] = json.loads(d["exposure_events"])
        d.pop("deleted", None)
        return MemoryRecord.from_row(d)

    def log_audit(
        self,
        record_id: str,
        trigger: str,
        component: str,
        risk_score: float | None = None,
        utility_score: float | None = None,
        action: str | None = None,
        detail: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO audit_log (timestamp, record_id, trigger, risk_score, utility_score,
                    action, component, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (clock.now(), record_id, trigger, risk_score, utility_score, action, component, detail),
            )
            self._conn.commit()

    def audit_for(self, record_id: str, tenant_id: str | None = None) -> list[dict]:
        """tenant_id, when given, scopes this to records owned by that
        tenant (via a join - records.tenant_id survives soft-delete, only
        content is nulled, so deleted records' history is still scoped
        correctly). Returns empty rather than another tenant's entries if
        record_id belongs to a different tenant - used by the API layer so
        an authenticated caller can't snoop another tenant's audit trail by
        guessing/knowing a record id."""
        with self._lock:
            if tenant_id:
                cur = self._conn.execute(
                    """
                    SELECT audit_log.* FROM audit_log
                    JOIN records ON audit_log.record_id = records.id
                    WHERE audit_log.record_id=? AND records.tenant_id=?
                    ORDER BY seq ASC
                    """,
                    (record_id, tenant_id),
                )
            else:
                cur = self._conn.execute(
                    "SELECT * FROM audit_log WHERE record_id=? ORDER BY seq ASC", (record_id,)
                )
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def audit_all(self, limit: int = 200, tenant_id: str | None = None) -> list[dict]:
        with self._lock:
            if tenant_id:
                cur = self._conn.execute(
                    """
                    SELECT audit_log.* FROM audit_log
                    JOIN records ON audit_log.record_id = records.id
                    WHERE records.tenant_id=?
                    ORDER BY seq DESC LIMIT ?
                    """,
                    (tenant_id, limit),
                )
            else:
                cur = self._conn.execute(
                    "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
                )
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def create_user(self, user_id: str, username: str, password_hash: str, tenant_id: str, role: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO users (id, username, password_hash, tenant_id, role, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, username, password_hash, tenant_id, role, time.time()),
            )
            self._conn.commit()

    def get_user_by_username(self, username: str) -> dict | None:
        with self._lock:
            cur = self._conn.execute("SELECT * FROM users WHERE username=?", (username,))
            row = cur.fetchone()
        return dict(row) if row else None

    def user_count(self) -> int:
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) AS c FROM users")
            return int(cur.fetchone()["c"])

    def close(self) -> None:
        with self._lock:
            self._conn.close()
