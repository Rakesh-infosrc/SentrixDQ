"""Databricks Delta queue reliability tests with an in-memory store."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone


class FakeDeltaStore:
    rows: dict[str, dict] = {}

    def __init__(self, *args, **kwargs):
        pass

    def upsert(self, doc_id, document, *, typed_values=None):
        merged = deepcopy(document)
        if typed_values:
            merged.update(typed_values)
        self.rows[doc_id] = merged

    def get(self, doc_id):
        row = self.rows.get(doc_id)
        return deepcopy(row) if row else None

    def list(self, *, filters=None, limit=None):
        rows = list(self.rows.values())
        for key, value in (filters or {}).items():
            rows = [r for r in rows if r.get(key) == value]
        return deepcopy(rows[:limit] if limit else rows)


def _queue(monkeypatch):
    from app.providers.databricks import queue_adapter

    FakeDeltaStore.rows = {}
    monkeypatch.setattr(queue_adapter, "DatabricksDeltaStore", FakeDeltaStore)
    q = queue_adapter.DatabricksQueueAdapter()
    q.visibility_timeout_sec = 1
    return q


def test_queue_publish_pull_ack_idempotent(monkeypatch):
    q = _queue(monkeypatch)
    mid = q.publish("scheduler", {"n": 1})
    messages = q.pull("scheduler", max_messages=1, timeout_sec=0)

    assert len(messages) == 1
    assert messages[0].message_id == mid
    assert FakeDeltaStore.rows[mid]["status"] == "IN_FLIGHT"

    messages[0].ack()
    messages[0].ack()
    assert FakeDeltaStore.rows[mid]["status"] == "ACKED"
    assert q.pull("scheduler", max_messages=1, timeout_sec=0) == []


def test_queue_nack_retries_until_poison(monkeypatch):
    q = _queue(monkeypatch)
    q.default_max_attempts = 2
    mid = q.publish("scheduler", {"n": 1})

    first = q.pull("scheduler", max_messages=1, timeout_sec=0)[0]
    first.nack()
    assert FakeDeltaStore.rows[mid]["status"] == "READY"

    second = q.pull("scheduler", max_messages=1, timeout_sec=0)[0]
    second.nack()
    assert FakeDeltaStore.rows[mid]["status"] == "POISON"
    assert q.pull("scheduler", max_messages=1, timeout_sec=0) == []


def test_queue_recovers_expired_inflight_message(monkeypatch):
    q = _queue(monkeypatch)
    mid = q.publish("scheduler", {"n": 1})
    msg = q.pull("scheduler", max_messages=1, timeout_sec=0)[0]
    assert msg.message_id == mid

    FakeDeltaStore.rows[mid]["locked_until"] = (
        datetime.now(timezone.utc) - timedelta(seconds=10)
    ).isoformat()
    recovered = q.pull("scheduler", max_messages=1, timeout_sec=0)

    assert len(recovered) == 1
    assert recovered[0].message_id == mid
    assert FakeDeltaStore.rows[mid]["attempt_count"] == 2
