"""
Shared resolution + slicing for asset governance drilldown (Phase 1 split APIs).

* One snapshot read or one live ``compute_asset_governance_summary`` per cache window.
* Split HTTP endpoints return small JSON slices from the same full payload.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any

from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.core.container import get_snapshot_repository
from app.services.dashboard.asset_summary_compute import compute_asset_governance_summary
from app.services.dashboard.widget_snapshot_serving import (
    build_widget_serving_meta,
    compute_snapshot_age_ms,
    log_drilldown_perf,
)
from app.cache.drilldown_redis_cache import redis_get_drilldown_full, redis_set_drilldown_full
from app.telemetry.drilldown_phase2_metrics import log_phase2_cache, log_worker_event

logger = logging.getLogger(__name__)

_LIVE_CACHE_LOCK = threading.Lock()
_LIVE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LIVE_CACHE_TTL_SEC = 60.0


def _cache_key(datasource: str, table_name: str, connection_key: str) -> str:
    return f"{(datasource or '').lower()}|{connection_key}|{table_name}"


def _attach_slice_meta(
    slice_payload: dict[str, Any],
    *,
    full_meta: dict[str, Any] | None,
    endpoint: str,
    tab: str,
) -> dict[str, Any]:
    out = dict(slice_payload)
    meta = dict(full_meta or {})
    meta["endpoint"] = endpoint
    meta["tab"] = tab
    out["_meta"] = meta
    return out


def slice_asset_header(full: dict[str, Any]) -> dict[str, Any]:
    stats = full.get("latest_stats") if isinstance(full.get("latest_stats"), dict) else {}
    slim_stats = {k: stats.get(k) for k in ("last_run", "failed", "passed", "dq_score", "total_rules") if k in stats}
    return {
        "datasource": full.get("datasource"),
        "table_name": full.get("table_name"),
        "failure_streak": full.get("failure_streak"),
        "dq_score": full.get("dq_score"),
        "explanation_summary": full.get("explanation_summary"),
        "incident": full.get("incident"),
        "latest_stats": slim_stats,
    }


def slice_asset_summary(full: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "datasource",
        "table_name",
        "failure_snapshot",
        "failure_streak",
        "latest_stats",
        "explanation_summary",
        "dq_score",
    )
    return {k: full[k] for k in keys if k in full}


def slice_asset_rules(full: dict[str, Any]) -> dict[str, Any]:
    return {
        "datasource": full.get("datasource"),
        "table_name": full.get("table_name"),
        "rule_wise_failures": full.get("rule_wise_failures") or [],
        "config": full.get("config"),
    }


def slice_asset_history(full: dict[str, Any]) -> dict[str, Any]:
    return {
        "datasource": full.get("datasource"),
        "table_name": full.get("table_name"),
        "history": full.get("history") or [],
    }


def slice_asset_metrics(full: dict[str, Any]) -> dict[str, Any]:
    return {
        "datasource": full.get("datasource"),
        "table_name": full.get("table_name"),
        "failure_snapshot": full.get("failure_snapshot"),
        "dq_score": full.get("dq_score"),
        "latest_stats": full.get("latest_stats"),
    }


def slice_asset_execution(full: dict[str, Any]) -> dict[str, Any]:
    details = full.get("execution_details")
    if isinstance(details, dict):
        return dict(details)
    return {
        "datasource": full.get("datasource"),
        "table_name": full.get("table_name"),
        "connection_id": full.get("connection_id"),
        "last_execution": None,
        "dq_score": full.get("dq_score"),
        "failed_rules": [],
        "failed_rules_count": 0,
        "schedule": {
            "enabled": False,
            "frequency": "daily",
            "time": "00:00",
            "timezone": "UTC",
            "cron_expression": None,
        },
        "run_duration_ms": None,
        "failure_trend": [],
        "execution_events_count": 0,
    }


def slice_asset_lineage_preview(full: dict[str, Any]) -> dict[str, Any]:
    preview = full.get("lineage_preview")
    if isinstance(preview, dict):
        return dict(preview)
    return {"upstream": [], "downstream": [], "is_cached": False, "freshness_status": "missing"}


def _empty_drilldown_payload(
    *,
    datasource: str,
    table_name: str,
    explanation_summary: str = "Snapshot pending refresh (live compute disabled on API path).",
) -> dict[str, Any]:
    return {
        "datasource": datasource,
        "table_name": table_name,
        "failure_snapshot": {"1d": 0, "7d": 0, "15d": 0, "30d": 0},
        "failure_streak": 0,
        "config": None,
        "history": [],
        "latest_stats": {},
        "rule_wise_failures": [],
        "incident": None,
        "all_incidents": [],
        "explanation_summary": explanation_summary,
        "dq_score": None,
        "execution_details": None,
        "lineage_preview": None,
    }


def enqueue_drilldown_snapshot_refresh(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_sec: int,
    background_tasks: BackgroundTasks,
    refresh_reason: str = "stale",
) -> None:
    settings = get_settings()
    if settings.drilldown_refresh_use_pubsub:
        from app.services.dashboard.drilldown_refresh_publish import publish_drilldown_refresh_request

        mid = publish_drilldown_refresh_request(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            env=env,
            ttl_seconds=ttl_sec,
            refresh_reason=refresh_reason,
        )
        log_worker_event(
            logger,
            worker="snapshot_refresh",
            event="pubsub_publish" if mid else "pubsub_publish_failed",
            asset_key=_cache_key(datasource, table_name, connection_id or ""),
            message_id=mid,
        )
        if mid is not None:
            return
        if not settings.drilldown_refresh_allow_background_fallback:
            log_worker_event(
                logger,
                worker="snapshot_refresh",
                event="refresh_skipped_no_fallback",
                asset_key=_cache_key(datasource, table_name, connection_id or ""),
            )
            return
    background_tasks.add_task(
        _refresh_asset_drilldown_snapshot_bg,
        datasource,
        table_name,
        connection_id,
        env,
        ttl_sec,
    )


async def _live_resolve_and_cache(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    conn_key: str,
    ck: str,
    background_tasks: BackgroundTasks,
    user_id: str,
    t0: float,
    env: str,
    ttl_sec: int,
    snap_version: int,
    snapshot_age_ms: float | None,
) -> dict[str, Any]:
    from app.services.dashboard.drilldown_payload_build import build_drilldown_snapshot_payload

    payload = await build_drilldown_snapshot_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    out = dict(payload)
    snapshots = get_snapshot_repository()
    background_tasks.add_task(
        snapshots.materialize_drilldown_snapshot,
        datasource,
        conn_key,
        table_name,
        env,
        dict(out),
        ttl_seconds=ttl_sec,
        snapshot_version=1,
    )
    background_tasks.add_task(
        redis_set_drilldown_full,
        datasource,
        conn_key or None,
        table_name,
        out,
    )
    read_mode = "live"
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    out["_meta"] = build_widget_serving_meta(
        read_mode=read_mode,
        snapshot_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
        connection_scope_key=conn_key or "none",
        ttl_seconds=ttl_sec,
        updated_at="",
    )
    out["_meta"]["endpoint"] = "asset-drill"
    out["_meta"]["stale_while_revalidate"] = False
    log_drilldown_perf(
        logger,
        endpoint="asset-drill-resolve",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=snap_version,
        ttl_seconds=ttl_sec,
        user_id=user_id,
        datasource=datasource,
        table_name=table_name,
        snapshot_age_ms=snapshot_age_ms,
        tab="resolve",
        cache_hit=False,
    )
    log_phase2_cache(
        logger,
        layer="live",
        hit=False,
        datasource=datasource,
        table_name=table_name,
        connection_scope=conn_key or "none",
    )
    with _LIVE_CACHE_LOCK:
        _LIVE_CACHE[ck] = (time.monotonic(), dict(out))
    return out


async def resolve_asset_drilldown_full_payload(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    bypass_snapshot: bool,
    stale_while_revalidate: bool,
    background_tasks: BackgroundTasks,
    user_id: str,
) -> dict[str, Any]:
    """
    Snapshot-first full drilldown payload (same contract as legacy ``/asset-summary``).

    Uses a short in-process cache after live compute to dedupe parallel tab fetches.

    When ``ALLOW_DRILLDOWN_LIVE_COMPUTE`` is false, never runs ``compute_asset_governance_summary``
    on the request path: serves Redis, Firestore (including stale), or a minimal deferred payload
    and enqueues refresh (Pub/Sub when ``DRILLDOWN_REFRESH_USE_PUBSUB`` is true, else BackgroundTasks).

    ``bypass_snapshot`` skips Redis/Firestore only when live compute is allowed; if live is
    disabled, cache layers are still consulted so the UI can show last-known state.
    """
    t0 = time.perf_counter()
    settings = get_settings()
    env = settings.environment.value
    snapshots = get_snapshot_repository()
    ttl_sec = snapshots.default_drilldown_ttl_sec
    conn_key = connection_id or ""
    ck = _cache_key(datasource, table_name, conn_key)
    skip_cache_layers = bypass_snapshot and settings.allow_drilldown_live_compute

    with _LIVE_CACHE_LOCK:
        hit = _LIVE_CACHE.get(ck)
    if hit and (time.monotonic() - hit[0]) < _LIVE_CACHE_TTL_SEC:
        cached = dict(hit[1])
        cached["_meta"] = dict(cached.get("_meta") or {})
        cached["_meta"]["cache_hit"] = "process"
        return cached

    read_mode = "live"
    snap_version = 1
    snapshot_age_ms: float | None = None
    doc_updated = ""

    if not skip_cache_layers:
        try:
            t_redis = time.perf_counter()
            rpayload = await asyncio.to_thread(
                redis_get_drilldown_full,
                datasource,
                conn_key or None,
                table_name,
            )
            if rpayload:
                payload = dict(rpayload)
                read_mode = "redis"
                snap_version = 1
                snapshot_age_ms = None
                doc_updated = ""
                ttl_redis = int(settings.redis_drilldown_ttl_seconds)
                payload["_meta"] = build_widget_serving_meta(
                    read_mode=read_mode,
                    snapshot_version=snap_version,
                    snapshot_age_ms=snapshot_age_ms,
                    connection_scope_key=conn_key or "none",
                    ttl_seconds=ttl_redis,
                    updated_at=doc_updated,
                )
                payload["_meta"]["endpoint"] = "asset-drill"
                payload["_meta"]["stale_while_revalidate"] = False
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_phase2_cache(
                    logger,
                    layer="redis",
                    hit=True,
                    datasource=datasource,
                    table_name=table_name,
                    connection_scope=conn_key or "none",
                    duration_ms=(time.perf_counter() - t_redis) * 1000.0,
                )
                log_drilldown_perf(
                    logger,
                    endpoint="asset-drill-resolve",
                    read_mode=read_mode,
                    duration_ms=elapsed_ms,
                    snapshot_version=snap_version,
                    ttl_seconds=ttl_redis,
                    user_id=user_id,
                    datasource=datasource,
                    table_name=table_name,
                    snapshot_age_ms=snapshot_age_ms,
                    tab="resolve",
                    cache_hit=True,
                    redis=True,
                )
                to_cache = dict(payload)
                with _LIVE_CACHE_LOCK:
                    _LIVE_CACHE[ck] = (time.monotonic(), to_cache)
                return payload
        except Exception as e:
            logger.warning("[asset-drill] redis read failed, continuing: %s", e)

        try:
            snap = await asyncio.to_thread(
                snapshots.read_drilldown_snapshot,
                datasource,
                conn_key,
                table_name,
            )
            if snap:
                snap_version = int(snap.get("snapshot_version") or 1)
                raw_ts = snap.get("updated_at")
                doc_updated = raw_ts if isinstance(raw_ts, str) else ""
                snapshot_age_ms = compute_snapshot_age_ms(doc_updated or None)
                fresh = snapshots.is_drilldown_snapshot_fresh(snap, ttl_sec=ttl_sec)
                if fresh:
                    payload = dict(snap.get("payload") or {})
                    read_mode = "snapshot"
                    payload["_meta"] = build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=conn_key or "none",
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    )
                    payload["_meta"]["endpoint"] = "asset-drill"
                    payload["_meta"]["stale_while_revalidate"] = False
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    log_drilldown_perf(
                        logger,
                        endpoint="asset-drill-resolve",
                        read_mode=read_mode,
                        duration_ms=elapsed_ms,
                        snapshot_version=snap_version,
                        ttl_seconds=ttl_sec,
                        user_id=user_id,
                        datasource=datasource,
                        table_name=table_name,
                        snapshot_age_ms=snapshot_age_ms,
                        tab="resolve",
                        cache_hit=True,
                    )
                    log_phase2_cache(
                        logger,
                        layer="firestore",
                        hit=True,
                        datasource=datasource,
                        table_name=table_name,
                        connection_scope=conn_key or "none",
                        read_mode="snapshot",
                    )
                    background_tasks.add_task(
                        redis_set_drilldown_full,
                        datasource,
                        conn_key or None,
                        table_name,
                        payload,
                    )
                    to_cache = dict(payload)
                    with _LIVE_CACHE_LOCK:
                        _LIVE_CACHE[ck] = (time.monotonic(), to_cache)
                    return payload
                if stale_while_revalidate:
                    payload = dict(snap.get("payload") or {})
                    read_mode = "stale"
                    payload["_meta"] = build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=conn_key or "none",
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    )
                    payload["_meta"]["endpoint"] = "asset-drill"
                    payload["_meta"]["stale_while_revalidate"] = True
                    enqueue_drilldown_snapshot_refresh(
                        datasource=datasource,
                        table_name=table_name,
                        connection_id=conn_key or None,
                        env=env,
                        ttl_sec=ttl_sec,
                        background_tasks=background_tasks,
                        refresh_reason="stale",
                    )
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    log_drilldown_perf(
                        logger,
                        endpoint="asset-drill-resolve",
                        read_mode=read_mode,
                        duration_ms=elapsed_ms,
                        snapshot_version=snap_version,
                        ttl_seconds=ttl_sec,
                        user_id=user_id,
                        datasource=datasource,
                        table_name=table_name,
                        snapshot_age_ms=snapshot_age_ms,
                        tab="resolve",
                        cache_hit=True,
                        swr=True,
                    )
                    log_phase2_cache(
                        logger,
                        layer="firestore",
                        hit=True,
                        datasource=datasource,
                        table_name=table_name,
                        connection_scope=conn_key or "none",
                        read_mode="stale",
                    )
                    background_tasks.add_task(
                        redis_set_drilldown_full,
                        datasource,
                        conn_key or None,
                        table_name,
                        payload,
                    )
                    to_cache = dict(payload)
                    with _LIVE_CACHE_LOCK:
                        _LIVE_CACHE[ck] = (time.monotonic(), to_cache)
                    try:
                        from app.telemetry.metrics import record_stale_response

                        record_stale_response(surface="asset_drilldown")
                    except Exception:
                        pass
                    return payload
                if not settings.allow_drilldown_live_compute:
                    payload = dict(snap.get("payload") or {})
                    read_mode = "stale"
                    payload["_meta"] = build_widget_serving_meta(
                        read_mode=read_mode,
                        snapshot_version=snap_version,
                        snapshot_age_ms=snapshot_age_ms,
                        connection_scope_key=conn_key or "none",
                        ttl_seconds=ttl_sec,
                        updated_at=doc_updated,
                    )
                    payload["_meta"]["endpoint"] = "asset-drill"
                    payload["_meta"]["stale_while_revalidate"] = False
                    enqueue_drilldown_snapshot_refresh(
                        datasource=datasource,
                        table_name=table_name,
                        connection_id=conn_key or None,
                        env=env,
                        ttl_sec=ttl_sec,
                        background_tasks=background_tasks,
                        refresh_reason="stale",
                    )
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    log_drilldown_perf(
                        logger,
                        endpoint="asset-drill-resolve",
                        read_mode=read_mode,
                        duration_ms=elapsed_ms,
                        snapshot_version=snap_version,
                        ttl_seconds=ttl_sec,
                        user_id=user_id,
                        datasource=datasource,
                        table_name=table_name,
                        snapshot_age_ms=snapshot_age_ms,
                        tab="resolve",
                        cache_hit=True,
                        swr=False,
                    )
                    log_phase2_cache(
                        logger,
                        layer="firestore",
                        hit=True,
                        datasource=datasource,
                        table_name=table_name,
                        connection_scope=conn_key or "none",
                        read_mode="stale_no_live",
                    )
                    background_tasks.add_task(
                        redis_set_drilldown_full,
                        datasource,
                        conn_key or None,
                        table_name,
                        payload,
                    )
                    to_cache = dict(payload)
                    with _LIVE_CACHE_LOCK:
                        _LIVE_CACHE[ck] = (time.monotonic(), to_cache)
                    try:
                        from app.telemetry.metrics import record_stale_response

                        record_stale_response(surface="asset_drilldown")
                    except Exception:
                        pass
                    return payload
        except Exception as e:
            if settings.allow_drilldown_live_compute:
                logger.warning("[asset-drill] snapshot read failed, falling back to live: %s", e)
            else:
                logger.warning("[asset-drill] snapshot read failed, deferred refresh only: %s", e)

    if bypass_snapshot and settings.allow_drilldown_live_compute:
        return await _live_resolve_and_cache(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            conn_key=conn_key,
            ck=ck,
            background_tasks=background_tasks,
            user_id=user_id,
            t0=t0,
            env=env,
            ttl_sec=ttl_sec,
            snap_version=snap_version,
            snapshot_age_ms=snapshot_age_ms,
        )

    if not settings.allow_drilldown_live_compute:
        out = _empty_drilldown_payload(datasource=datasource, table_name=table_name)
        enqueue_drilldown_snapshot_refresh(
            datasource=datasource,
            table_name=table_name,
            connection_id=conn_key or None,
            env=env,
            ttl_sec=ttl_sec,
            background_tasks=background_tasks,
            refresh_reason="miss",
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        out["_meta"] = build_widget_serving_meta(
            read_mode="deferred",
            snapshot_version=snap_version,
            snapshot_age_ms=snapshot_age_ms,
            connection_scope_key=conn_key or "none",
            ttl_seconds=ttl_sec,
            updated_at="",
        )
        out["_meta"]["endpoint"] = "asset-drill"
        out["_meta"]["stale_while_revalidate"] = False
        log_drilldown_perf(
            logger,
            endpoint="asset-drill-resolve",
            read_mode="deferred",
            duration_ms=elapsed_ms,
            snapshot_version=snap_version,
            ttl_seconds=ttl_sec,
            user_id=user_id,
            datasource=datasource,
            table_name=table_name,
            snapshot_age_ms=snapshot_age_ms,
            tab="resolve",
            cache_hit=False,
        )
        log_phase2_cache(
            logger,
            layer="live",
            hit=False,
            datasource=datasource,
            table_name=table_name,
            connection_scope=conn_key or "none",
            read_mode="deferred",
            compute_skipped=True,
        )
        try:
            from app.telemetry.metrics import record_deferred_response

            record_deferred_response(surface="asset_drilldown")
        except Exception:
            pass
        return out

    return await _live_resolve_and_cache(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        conn_key=conn_key,
        ck=ck,
        background_tasks=background_tasks,
        user_id=user_id,
        t0=t0,
        env=env,
        ttl_sec=ttl_sec,
        snap_version=snap_version,
        snapshot_age_ms=snapshot_age_ms,
    )


async def _refresh_asset_drilldown_snapshot_bg(
    datasource: str,
    table_name: str,
    connection_key: str | None,
    env: str,
    ttl_sec: int,
) -> None:
    try:
        from app.services.dashboard.drilldown_payload_build import build_drilldown_snapshot_payload

        payload = await build_drilldown_snapshot_payload(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_key if connection_key else None,
        )
        get_snapshot_repository().materialize_drilldown_snapshot(
            datasource,
            connection_key or "",
            table_name,
            env,
            dict(payload),
            ttl_seconds=ttl_sec,
            snapshot_version=1,
        )
    except Exception as e:
        logger.warning("[asset-drill] snapshot refresh failed: %s", e)
