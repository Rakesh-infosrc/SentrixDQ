"""Unit tests for MetadataCacheService (Metadata Serving Layer)."""

from __future__ import annotations

import threading
import time

import pytest

from app.services.cache.metadata.service import MetadataCacheService


@pytest.fixture
def cache(monkeypatch):
    monkeypatch.setattr(
        "app.services.cache.metadata.service.get_settings",
        lambda: type(
            "S",
            (),
            {
                "dq_metadata_cache_enabled": True,
                "dq_cache_provider": "memory",
                "dq_cache_max_entries": 1000,
                "dq_cache_refresh_max_workers": 2,
                "dq_cache_refresh_timeout_sec": 5,
                "dq_cache_refresh_retry_seconds": 1,
                "dq_cache_refresh_max_retries": 1,
                "dq_cache_stale_max_seconds": 3600,
            },
        )(),
    )
    svc = MetadataCacheService()
    svc.clear_all()
    yield svc
    svc.clear_all()


def test_cache_hit(cache):
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return {"v": 1}

    key = "table_config:DEV:databricks:t1:none"
    assert cache.get_or_load(key, namespace="table_config", loader=loader) == {"v": 1}
    assert cache.get_or_load(key, namespace="table_config", loader=loader) == {"v": 1}
    assert calls["n"] == 1
    assert cache.get_stats().hits >= 1


def test_cache_invalidate(cache):
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return calls["n"]

    key = "rules:DEV:databricks:t1:none"
    cache.get_or_load(key, namespace="rules", loader=loader)
    cache.invalidate(key)
    assert cache.get_or_load(key, namespace="rules", loader=loader) == 2
    assert calls["n"] == 2


def test_coerce_table_config_from_store_doc():
    from app.services.config_store import _coerce_table_config

    doc = {
        "table_name": "t1",
        "config_json": {
            "table_name": "t1",
            "datasource": "databricks",
            "execution_engine": "sql",
            "rules": [
                {
                    "rule_id": "R-1",
                    "expectation": "expect_column_values_to_not_be_null",
                    "column": "c",
                    "severity": "HIGH",
                }
            ],
        },
    }
    cfg = _coerce_table_config(doc)
    assert cfg is not None
    assert len(cfg.rules) == 1


def test_put_write_through_does_not_poison_table_config(cache):
    key = "connection:databricks:abc"
    cache.put(key, {"id": "abc"}, namespace="connections")
    calls = {"n": 0}
    result = cache.get_or_load(key, namespace="connections", loader=lambda: calls.__setitem__("n", 1) or {"x": 1})
    assert result == {"id": "abc"}
    assert calls["n"] == 0


def test_version_guard_on_refresh(cache, monkeypatch):
    monkeypatch.setattr(
        "app.services.cache.metadata.service.ttl_seconds",
        lambda _ns: 0.05,
    )
    key = "schedule:databricks:t1:conn1"
    cache.put(key, {"old": True}, namespace="schedules")
    time.sleep(0.06)
    started_version = cache._provider.get(key).version  # noqa: SLF001
    cache.put(key, {"new": True}, namespace="schedules")
    applied = cache.apply_refresh_result(
        key,
        {"stale_refresh": True},
        namespace="schedules",
        started_version=started_version,
    )
    assert applied is False
    entry = cache._provider.get(key)  # noqa: SLF001
    assert entry.value == {"new": True}


def test_stale_served_without_blocking(cache, monkeypatch):
    monkeypatch.setattr(
        "app.services.cache.metadata.service.ttl_seconds",
        lambda _ns: 0.01,
    )
    key = "scope:conn1"
    cache.put(key, {"scope": "a"}, namespace="scope")
    time.sleep(0.05)

    def slow_loader():
        time.sleep(0.5)
        return {"scope": "b"}

    started = time.perf_counter()
    result = cache.get_or_load(key, namespace="scope", loader=slow_loader)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert result == {"scope": "a"}
    assert elapsed_ms < 200
    assert cache.get_stats().stale_served >= 1


def test_single_flight_on_miss(cache):
    key = "connections:list:databricks"
    barrier = threading.Barrier(3)
    results: list[int] = []
    lock = threading.Lock()
    calls = {"n": 0}

    def loader():
        with lock:
            calls["n"] += 1
            val = calls["n"]
        time.sleep(0.1)
        return val

    def worker():
        barrier.wait(timeout=5)
        v = cache.get_or_load(key, namespace="connections", loader=loader)
        results.append(v)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert calls["n"] == 1
    assert len(set(results)) == 1
