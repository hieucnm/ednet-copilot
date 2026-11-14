import sqlite3

import pytest

from ednet.audit import GENESIS_HASH, AuditLog, SQLiteAuditStore


def fill(log: AuditLog, n: int = 3) -> None:
    for i in range(n):
        log.append("u1", "act", f"s{i}", {"i": i, "vi": "Nguyễn Văn An"})


def test_chain_links_and_verifies():
    log = AuditLog()
    fill(log)
    ev = log.events()
    assert [e.seq for e in ev] == [1, 2, 3]
    assert ev[0].prev_hash == GENESIS_HASH
    assert ev[1].prev_hash == ev[0].hash
    assert log.verify().ok and log.verify().checked == 3


def test_in_memory_tamper_is_detected():
    log = AuditLog()
    fill(log)
    store = log._store
    e = store._events[1]
    store._events[1] = type(e)(e.seq, e.ts, "attacker", e.action, e.subject, e.payload, e.prev_hash, e.hash)
    res = log.verify()
    assert not res.ok and res.bad_seq == 2


def test_payload_tamper_is_detected():
    log = AuditLog()
    fill(log)
    store = log._store
    e = store._events[0]
    store._events[0] = type(e)(e.seq, e.ts, e.actor, e.action, e.subject, {"i": 999}, e.prev_hash, e.hash)
    res = log.verify()
    assert not res.ok and res.bad_seq == 1


def test_truncation_detected_only_with_anchored_head():
    log = AuditLog()
    fill(log, 4)
    anchor = log.head()
    log._store._events.pop()  # drop the last event
    assert log.verify().ok  # chain alone cannot see truncation
    res = log.verify(expected_head=anchor)
    assert not res.ok and "head mismatch" in res.reason


def test_sqlite_store_rejects_update_and_delete():
    store = SQLiteAuditStore()
    log = AuditLog(store)
    fill(log)
    with pytest.raises(sqlite3.DatabaseError):
        store.conn.execute("UPDATE audit_events SET actor='x' WHERE seq=1")
    with pytest.raises(sqlite3.DatabaseError):
        store.conn.execute("DELETE FROM audit_events WHERE seq=1")
    assert log.verify().ok


def test_privileged_rewrite_in_sqlite_is_still_detected():
    store = SQLiteAuditStore()
    log = AuditLog(store)
    fill(log)
    store.conn.execute("DROP TRIGGER audit_no_update")  # a DBA removes the guard...
    store.conn.execute("UPDATE audit_events SET actor='attacker' WHERE seq=2")  # ...and rewrites history
    store.conn.commit()
    res = log.verify()
    assert not res.ok and res.bad_seq == 2


def test_payload_must_be_json_serialisable():
    log = AuditLog()
    with pytest.raises(TypeError):
        log.append("u", "a", "s", {"bad": object()})
