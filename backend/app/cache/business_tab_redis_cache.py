"""Redis cache for Business Impact and Orchestration (pipeline) GET responses."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.cache.cache_keys import asset_business_impact_redis_key, asset_orchestration_redis_key
from app.cache.redis_client import get_redis_client
from app.core.config import get_settings
from app.telemetry.dashboard_metrics import record_redis_cache_op

logger = logging.getLogger(__name__)

_SURFACE_IMPACT = "business_impact"
_SURFACE_PIPELINE = "orchestration"


def _norm_business_table(table_name: str) -> str:
    return (table_name or "").strip().lower()


def _default_json(obj: Any) -> str:
    try:
        return str(obj)
    except Exception:
        return ""


def _get_ttl() -> int:
    settings = get_settings()
    return max(60, int(getattr(settings, "redis_business_tab_ttl_seconds", 600)))


def redis_delete_business_impact(
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> None:
    r = get_redis_client()
    if r is None:
        return
    key = asset_business_impact_redis_key(datasource, connection_id, _norm_business_table(table_name))
    try:
        r.delete(key)
    except Exception as e:
        logger.debug("[redis] business_impact delete failed: %s", e)


def redis_get_business_impact(
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> dict[str, Any] | None:
    r = get_redis_client()
    if r is None:
        return None
    key = asset_business_impact_redis_key(datasource, connection_id, _norm_business_table(table_name))
    t0 = time.perf_counter()
    try:
        raw = r.get(key)
        if not raw:
            record_redis_cache_op(
                surface=_SURFACE_IMPACT, op="get", result="miss",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return None
        data = json.loads(raw)
        if isinstance(data, dict):
            record_redis_cache_op(
                surface=_SURFACE_IMPACT, op="get", result="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return dict(data)
        return None
    except Exception as e:
        logger.debug("[redis] business_impact get failed: %s", e)
        record_redis_cache_op(
            surface=_SURFACE_IMPACT, op="get", result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return None


def redis_set_business_impact(
    datasource: str,
    connection_id: str | None,
    table_name: str,
    payload: dict[str, Any],
) -> None:
    r = get_redis_client()
    if r is None:
        return
    key = asset_business_impact_redis_key(datasource, connection_id, _norm_business_table(table_name))
    ttl = _get_ttl()
    blob = json.dumps(payload, default=_default_json)
    t0 = time.perf_counter()
    try:
        r.setex(key, ttl, blob)
        record_redis_cache_op(
            surface=_SURFACE_IMPACT, op="set", result="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            payload_bytes=len(blob.encode("utf-8", errors="replace")),
        )
    except Exception as e:
        logger.debug("[redis] business_impact set failed: %s", e)


def redis_get_pipeline(
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> dict[str, Any] | None:
    r = get_redis_client()
    if r is None:
        return None
    key = asset_orchestration_redis_key(datasource, connection_id, table_name)
    t0 = time.perf_counter()
    try:
        raw = r.get(key)
        if not raw:
            record_redis_cache_op(
                surface=_SURFACE_PIPELINE, op="get", result="miss",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return None
        data = json.loads(raw)
        if isinstance(data, dict):
            record_redis_cache_op(
                surface=_SURFACE_PIPELINE, op="get", result="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return dict(data)
        return None
    except Exception as e:
        logger.debug("[redis] pipeline get failed: %s", e)
        return None


def redis_set_pipeline(
    datasource: str,
    connection_id: str | None,
    table_name: str,
    payload: dict[str, Any],
) -> None:
    r = get_redis_client()
    if r is None:
        return
    key = asset_orchestration_redis_key(datasource, connection_id, table_name)
    ttl = _get_ttl()
    blob = json.dumps(payload, default=_default_json)
    t0 = time.perf_counter()
    try:
        r.setex(key, ttl, blob)
        record_redis_cache_op(
            surface=_SURFACE_PIPELINE, op="set", result="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            payload_bytes=len(blob.encode("utf-8", errors="replace")),
        )
    except Exception as e:
        logger.debug("[redis] pipeline set failed: %s", e)
