"""
Redis hot cache for upstream table DQ health (schedule / tables UI).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.cache.cache_keys import upstream_health_redis_key
from app.cache.redis_client import get_redis_client
from app.core.config import get_settings
from app.telemetry.dashboard_metrics import record_redis_cache_op
from app.telemetry.metric_labels import SURFACE_UPSTREAM_HEALTH

logger = logging.getLogger(__name__)


def _default_json(obj: Any) -> str:
    try:
        return str(obj)
    except Exception:
        return ""


def redis_get_upstream_health(
    env: str,
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> dict[str, Any] | None:
    r = get_redis_client()
    if r is None:
        record_redis_cache_op(surface=SURFACE_UPSTREAM_HEALTH, op="get", result="miss", duration_ms=None)
        return None
    key = upstream_health_redis_key(env, datasource, connection_id, table_name)
    t0 = time.perf_counter()
    try:
        raw = r.get(key)
        if not raw:
            record_redis_cache_op(
                surface=SURFACE_UPSTREAM_HEALTH,
                op="get",
                result="miss",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return None
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("payload"), dict):
            record_redis_cache_op(
                surface=SURFACE_UPSTREAM_HEALTH,
                op="get",
                result="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return dict(data["payload"])
        record_redis_cache_op(
            surface=SURFACE_UPSTREAM_HEALTH,
            op="get",
            result="miss",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return None
    except Exception as e:
        logger.debug("[redis] upstream_health get failed key=%s: %s", key, e)
        record_redis_cache_op(
            surface=SURFACE_UPSTREAM_HEALTH,
            op="get",
            result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return None


def redis_set_upstream_health(
    env: str,
    datasource: str,
    connection_id: str | None,
    table_name: str,
    payload: dict[str, Any],
) -> None:
    r = get_redis_client()
    if r is None:
        return
    settings = get_settings()
    ttl = max(30, int(settings.redis_upstream_health_ttl_seconds))
    key = upstream_health_redis_key(env, datasource, connection_id, table_name)
    clean = {k: v for k, v in payload.items() if k != "_meta"}
    blob = json.dumps({"payload": clean}, default=_default_json)
    t0 = time.perf_counter()
    try:
        r.setex(key, ttl, blob)
        blen = len(blob.encode("utf-8", errors="replace"))
        record_redis_cache_op(
            surface=SURFACE_UPSTREAM_HEALTH,
            op="set",
            result="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            payload_bytes=blen,
        )
    except Exception as e:
        logger.debug("[redis] upstream_health set failed key=%s: %s", key, e)
        record_redis_cache_op(
            surface=SURFACE_UPSTREAM_HEALTH,
            op="set",
            result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
