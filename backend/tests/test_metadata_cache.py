"""Unit tests for metadata TTL cache shim (backward compatibility)."""

from __future__ import annotations

from app.services.cache.metadata.service import MetadataCacheService
from app.services.platform import metadata_cache


def test_metadata_cache_hit(monkeypatch):
    svc = MetadataCacheService()
    svc.clear_all()
    monkeypatch.setattr("app.services.platform.metadata_cache.get_metadata_cache_service", lambda: svc)
    monkeypatch.setattr(
        "app.services.cache.metadata.service.get_settings",
        lambda: type("S", (), {"dq_metadata_cache_enabled": True})(),
    )
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return {"v": 1}

    assert metadata_cache.get_or_load("ns", ("k",), loader) == {"v": 1}
    assert metadata_cache.get_or_load("ns", ("k",), loader) == {"v": 1}
    assert calls["n"] == 1


def test_metadata_cache_invalidate(monkeypatch):
    svc = MetadataCacheService()
    svc.clear_all()
    monkeypatch.setattr("app.services.platform.metadata_cache.get_metadata_cache_service", lambda: svc)
    monkeypatch.setattr(
        "app.services.cache.metadata.service.get_settings",
        lambda: type("S", (), {"dq_metadata_cache_enabled": True})(),
    )
    metadata_cache.get_or_load("ns", ("k",), lambda: {"v": 1})
    metadata_cache.invalidate("ns", "k")
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return {"v": 2}

    assert metadata_cache.get_or_load("ns", ("k",), loader) == {"v": 2}
    assert calls["n"] == 1
