"""Namespace-specific TTL resolution from settings."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings

_NAMESPACE_DEFAULTS: dict[str, int] = {
    "connections": 300,
    "catalog": 300,
    "rules": 120,
    "table_config": 120,
    "schedules": 60,
    "dashboard": 30,
    "execution_summary": 15,
    "execution_history": 30,
    "discovery": 300,
    "scope": 300,
    "configured_tables": 120,
}


@lru_cache(maxsize=1)
def _ttl_map() -> dict[str, int]:
    s = get_settings()
    legacy = int(getattr(s, "dq_metadata_cache_ttl_seconds", 60) or 60)
    return {
        "connections": int(getattr(s, "dq_cache_ttl_connections", 300) or 300),
        "catalog": int(getattr(s, "dq_cache_ttl_catalog", 300) or 300),
        "rules": int(getattr(s, "dq_cache_ttl_rules", 120) or 120),
        "table_config": int(getattr(s, "dq_cache_ttl_table_config", 120) or 120),
        "schedules": int(getattr(s, "dq_cache_ttl_schedules", 60) or 60),
        "dashboard": int(getattr(s, "dq_cache_ttl_dashboard", 30) or 30),
        "execution_summary": int(getattr(s, "dq_cache_ttl_execution_summary", 15) or 15),
        "execution_history": int(getattr(s, "dq_cache_ttl_execution_history", 30) or 30),
        "discovery": int(getattr(s, "dq_cache_ttl_discovery", 300) or 300),
        "scope": int(getattr(s, "dq_cache_ttl_scope", 300) or 300),
        "configured_tables": int(getattr(s, "dq_cache_ttl_table_config", 120) or legacy),
    }


def ttl_seconds(namespace: str) -> float:
    ns = (namespace or "").strip().lower()
    return float(_ttl_map().get(ns, _NAMESPACE_DEFAULTS.get(ns, 60)))


def all_ttl_by_namespace() -> dict[str, int]:
    return {k: int(v) for k, v in _ttl_map().items()}


def clear_ttl_cache() -> None:
    _ttl_map.cache_clear()
