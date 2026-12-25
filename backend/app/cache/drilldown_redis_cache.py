"""
Redis read-through cache for asset drilldown full payload (Phase 2).

* Stores JSON-serializable dict (typically without ``_meta``; resolver re-augments).
* Uses TTL from settings ``redis_drilldown_ttl_seconds``.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.cache.cache_keys import asset_drilldown_redis_key
from app.cache.redis_client import get_redis_client
from app.core.config import get_settings
from app.telemetry.dashboard_metrics import record_redis_cache_op
from app.telemetry.metric_labels import SURFACE_ASSET_DRILLDOWN

logger = logging.getLogger(__name__)


def _default_json(obj: Any) -> str:
    try:
        return str(obj)
    except Exception:
        return ""


def redis_get_drilldown_full(
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> dict[str, Any] | None:
    r = get_redis_client()
    if r is None:
        record_redis_cache_op(surface=SURFACE_ASSET_DRILLDOWN, op="get", result="miss", duration_ms=None)
        return None
    key = asset_drilldown_redis_key(datasource, connection_id, table_name)
    t0 = time.perf_counter()
    try:
        raw = r.get(key)
        if not raw:
            record_redis_cache_op(
                surface=SURFACE_ASSET_DRILLDOWN,
                op="get",
                result="miss",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return None
        from app.services.cache.redis_compression import maybe_decompress_payload

        text = maybe_decompress_payload(raw)
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("payload"), dict):
            record_redis_cache_op(
                surface=SURFACE_ASSET_DRILLDOWN,
                op="get",
                result="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return dict(data["payload"])
        if isinstance(data, dict):
            record_redis_cache_op(
                surface=SURFACE_ASSET_DRILLDOWN,
                op="get",
                result="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
            return dict(data)
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="get",
            result="miss",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return None
    except Exception as e:
        logger.debug("[redis] drilldown get failed key=%s: %s", key, e)
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="get",
            result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return None


def redis_set_drilldown_full(
    datasource: str,
    connection_id: str | None,
    table_name: str,
    payload: dict[str, Any],
) -> None:
    """Persist payload under TTL (strip _meta before store)."""
    r = get_redis_client()
    if r is None:
        return
    settings = get_settings()
    ttl = max(30, int(settings.redis_drilldown_ttl_seconds))
    key = asset_drilldown_redis_key(datasource, connection_id, table_name)
    clean = {k: v for k, v in payload.items() if k != "_meta"}
    blob = json.dumps({"payload": clean}, default=_default_json)
    from app.services.cache.redis_compression import maybe_compress_payload
    from app.telemetry.metrics import record_redis_compression_bytes_saved

    stored, saved, algo = maybe_compress_payload(blob)
    if saved > 0:
        try:
            record_redis_compression_bytes_saved(algorithm=algo, saved_bytes=saved)
        except Exception:
            pass
    t0 = time.perf_counter()
    try:
        r.setex(key, ttl, stored)
        blen = len(stored.encode("utf-8", errors="replace"))
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="set",
            result="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            payload_bytes=blen,
        )
    except Exception as e:
        logger.debug("[redis] drilldown set failed key=%s: %s", key, e)
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="set",
            result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )


def redis_delete_drilldown_full(datasource: str, connection_id: str | None, table_name: str) -> None:
    r = get_redis_client()
    if r is None:
        return
    key = asset_drilldown_redis_key(datasource, connection_id, table_name)
    t0 = time.perf_counter()
    try:
        r.delete(key)
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="delete",
            result="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
    except Exception as e:
        logger.debug("[redis] drilldown delete failed key=%s: %s", key, e)
        record_redis_cache_op(
            surface=SURFACE_ASSET_DRILLDOWN,
            op="delete",
            result="error",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
