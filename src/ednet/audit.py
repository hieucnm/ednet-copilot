"""Tamper-evident audit log: an append-only, hash-chained event list.

Honest scope: the chain *detects* modification of earlier events. It does not stop
a database administrator from rewriting rows, and truncation of the tail is only
detectable if the head hash was anchored elsewhere (pass ``expected_head``).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    ts: str
    actor: str
    action: str
    subject: str
    payload: dict
    prev_hash: str
    hash: str


def _canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compute_hash(seq: int, ts: str, actor: str, action: str, subject: str, payload: dict, prev_hash: str) -> str:
    body = {
        "seq": seq,
        "ts": ts,
        "actor": actor,
        "action": action,
        "subject": subject,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return hashlib.sha256(_canonical(body)).hexdigest()


class AuditStore(Protocol):
    def append(self, event: AuditEvent) -> None: ...
    def last(self) -> AuditEvent | None: ...
    def all(self) -> list[AuditEvent]: ...


class InMemoryAuditStore:
    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self._events.append(event)

    def last(self) -> AuditEvent | None:
        return self._events[-1] if self._events else None

    def all(self) -> list[AuditEvent]:
        return list(self._events)


class SQLiteAuditStore:
    """SQLite store whose triggers reject UPDATE and DELETE (append-only at the DB layer)."""

    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                seq INTEGER PRIMARY KEY,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                subject TEXT NOT NULL,
                payload TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                hash TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events
            BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events
            BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
            """
        )

    @staticmethod
    def _row_to_event(row: tuple) -> AuditEvent:
        seq, ts, actor, action, subject, payload, prev_hash, h = row
        return AuditEvent(seq, ts, actor, action, subject, json.loads(payload), prev_hash, h)

    def append(self, event: AuditEvent) -> None:
        self.conn.execute(
            "INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?)",
            (
                event.seq,
                event.ts,
                event.actor,
                event.action,
                event.subject,
                json.dumps(event.payload, sort_keys=True, ensure_ascii=False),
                event.prev_hash,
                event.hash,
            ),
        )
        self.conn.commit()

    def last(self) -> AuditEvent | None:
        row = self.conn.execute("SELECT * FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
        return self._row_to_event(row) if row else None

    def all(self) -> list[AuditEvent]:
        rows = self.conn.execute("SELECT * FROM audit_events ORDER BY seq").fetchall()
        return [self._row_to_event(r) for r in rows]


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    checked: int
    bad_seq: int | None = None
    reason: str = ""


class AuditLog:
    def __init__(self, store: AuditStore | None = None, clock: Callable[[], str] | None = None) -> None:
        self._store = store or InMemoryAuditStore()
        self._clock = clock or (lambda: datetime.now(timezone.utc).isoformat())
        self._lock = threading.Lock()

    def append(self, actor: str, action: str, subject: str = "", payload: dict | None = None) -> AuditEvent:
        payload = payload or {}
        json.dumps(payload)  # fail early if the payload is not JSON-serialisable
        with self._lock:
            prev = self._store.last()
            seq = prev.seq + 1 if prev else 1
            prev_hash = prev.hash if prev else GENESIS_HASH
            ts = self._clock()
            h = compute_hash(seq, ts, actor, action, subject, payload, prev_hash)
            event = AuditEvent(seq, ts, actor, action, subject, payload, prev_hash, h)
            self._store.append(event)
            return event

    def events(self) -> list[AuditEvent]:
        return self._store.all()

    def head(self) -> str:
        last = self._store.last()
        return last.hash if last else GENESIS_HASH

    def verify(self, expected_head: str | None = None) -> VerifyResult:
        events = self._store.all()
        prev_hash = GENESIS_HASH
        for i, e in enumerate(events, start=1):
            if e.seq != i:
                return VerifyResult(False, i - 1, e.seq, "sequence gap or reorder")
            if e.prev_hash != prev_hash:
                return VerifyResult(False, i - 1, e.seq, "prev_hash does not match previous event")
            if compute_hash(e.seq, e.ts, e.actor, e.action, e.subject, e.payload, e.prev_hash) != e.hash:
                return VerifyResult(False, i - 1, e.seq, "event content does not match its hash")
            prev_hash = e.hash
        if expected_head is not None and prev_hash != expected_head:
            return VerifyResult(False, len(events), None, "head mismatch (truncation or rewrite after anchor)")
        return VerifyResult(True, len(events))
