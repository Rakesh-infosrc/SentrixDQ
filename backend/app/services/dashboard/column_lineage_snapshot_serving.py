"""
Snapshot-first column lineage for GET /kpi/lineage/columns (Phase 3b).

Redis → Firestore ``column_lineage_snapshots`` → deferred + async refresh; no UC on GET when disabled.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.core.container import get_snapshot_repository
from app.cache.column_lineage_redis_cache import redis_get_column_lineage_snapshot
from app.services.dashboard_lineage_service import DashboardLineageService
from app.services.dashboard.column_lineage_refresh_job import normalize_columns_key

logger = logging.getLogger(__name__)


def _meta(
    *,
    read_mode: str,
    refresh_enqueued: bool,
    freshness_status: str,
    lineage_version: int,
    duration_ms: float,
) -> dict[str, Any]:
    return {
        "read_mode": read_mode,
        "refresh_enqueued": refresh_enqueued,
        "freshness_status": freshness_status,
        "lineage_version": lineage_version,
        "duration_ms": round(duration_ms, 1),
    }


def _empty_response(table_name: str, target_cols: list[str]) -> dict[str, Any]:
    return {
        "table": table_name,
        "columns": [{"column": c, "sources": []} for c in target_cols],
    }


def enqueue_column_lineage_refresh(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    columns: list[str],
    columns_key: str,
    env: str,
    ttl_sec: int,
    reason: str,
    background_tasks: BackgroundTasks,
    lineage_version: int = 1,
) -> None:
    settings = get_settings()
    if not connection_id:
        logger.warning("[column_lineage_serving] skip enqueue (no connection_id) table=%s", table_name)
        return
    if settings.column_lineage_refresh_use_pubsub:
        from app.services.dashboard.column_lineage_refresh_publish import publish_column_lineage_refresh_request

        mid = publish_column_lineage_refresh_request(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            columns=columns,
            columns_key=columns_key,
            env=env,
            ttl_seconds=ttl_sec,
            reason=reason,
            lineage_version=lineage_version,
        )
        if mid is not None:
            return
        if not settings.column_lineage_refresh_allow_background_fallback:
            logger.info("[column_lineage_serving] refresh skipped (no pubsub fallback) table=%s", table_name)
            return

    def _bg() -> None:
        import asyncio

        from app.services.dashboard.column_lineage_refresh_job import (
            ColumnLineageRefreshJob,
            execute_column_lineage_refresh_job,
        )

        job = ColumnLineageRefreshJob(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            columns=tuple(columns),
            columns_key=columns_key,
            env=env,
            ttl_seconds=ttl_sec,
            reason=reason,
            lineage_version=lineage_version,
        )
        try:
            asyncio.run(execute_column_lineage_refresh_job(job, refresh_correlation_id="api-bg"))
        except Exception as e:
            logger.warning("[column_lineage_serving] background refresh failed: %s", e)

    background_tasks.add_task(_bg)


async def resolve_column_lineage_no_uc(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    target_cols: list[str],
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """
    Returns API-shaped dict: table, columns, _column_lineage_meta (merge into _meta at route).
    """
    t0 = time.perf_counter()
    settings = get_settings()
    env = settings.environment.value
    snapshots = get_snapshot_repository()
    ttl_snap = int(settings.column_lineage_snapshot_ttl_seconds or snapshots.default_column_lineage_ttl_sec)
    if not target_cols:
        elapsed = (time.perf_counter() - t0) * 1000.0
        body = _empty_response(table_name, [])
        body["_column_lineage_meta"] = _meta(
            read_mode="deferred",
            refresh_enqueued=False,
            freshness_status="partial",
            lineage_version=1,
            duration_ms=elapsed,
        )
        try:
            from app.telemetry.metrics import record_deferred_response

            record_deferred_response(surface="column_lineage")
        except Exception:
            pass
        return body

    columns_key = normalize_columns_key(target_cols)
    dash = DashboardLineageService()
    resolved_cid = connection_id
    if resolved_cid == "default":
        resolved_cid = await asyncio.to_thread(dash._get_best_connection_id)
    conn_key = resolved_cid or ""

    def _read_redis() -> dict[str, Any] | None:
        return redis_get_column_lineage_snapshot(env, datasource, conn_key or None, table_name, columns_key)

    def _read_fs() -> dict[str, Any] | None:
        return snapshots.read_column_lineage_snapshot(datasource, conn_key, table_name, columns_key)

    rpayload = await asyncio.to_thread(_read_redis)
    if rpayload and isinstance(rpayload, dict) and "columns" in rpayload:
        cols = rpayload.get("columns")
        if not isinstance(cols, list):
            cols = []
        lv = int(rpayload.get("lineage_version") or 1)
        partial = True
        for x in cols:
            if isinstance(x, dict) and (x.get("sources") or []):
                partial = False
                break
        elapsed = (time.perf_counter() - t0) * 1000.0
        out = {"table": rpayload.get("table") or table_name, "columns": cols}
        out["_column_lineage_meta"] = _meta(
            read_mode="redis",
            refresh_enqueued=False,
            freshness_status="partial" if partial else "fresh",
            lineage_version=lv,
            duration_ms=elapsed,
        )
        return out

    snap = await asyncio.to_thread(_read_fs)
    if snap:
        snap_version = int(snap.get("snapshot_version") or 1)
        fresh = snapshots.is_column_lineage_snapshot_fresh(snap, ttl_sec=ttl_snap)
        payload = dict(snap.get("payload") or {})
        cols = payload.get("columns")
        if not isinstance(cols, list):
            cols = []
        lv = int(payload.get("lineage_version") or snap_version)
        partial = True
        for x in cols:
            if isinstance(x, dict) and (x.get("sources") or []):
                partial = False
                break
        if fresh:
            elapsed = (time.perf_counter() - t0) * 1000.0
            out = {"table": payload.get("table") or table_name, "columns": cols}
            out["_column_lineage_meta"] = _meta(
                read_mode="snapshot",
                refresh_enqueued=False,
                freshness_status="partial" if partial else "fresh",
                lineage_version=lv,
                duration_ms=elapsed,
            )
            return out
        enqueue_column_lineage_refresh(
            datasource=datasource,
            table_name=table_name,
            connection_id=resolved_cid if resolved_cid != "default" else None,
            columns=list(target_cols),
            columns_key=columns_key,
            env=env,
            ttl_sec=ttl_snap,
            reason="stale",
            background_tasks=background_tasks,
            lineage_version=lv,
        )
        elapsed = (time.perf_counter() - t0) * 1000.0
        out = {"table": payload.get("table") or table_name, "columns": cols}
        out["_column_lineage_meta"] = _meta(
            read_mode="stale",
            refresh_enqueued=True,
            freshness_status="stale",
            lineage_version=lv,
            duration_ms=elapsed,
        )
        try:
            from app.telemetry.metrics import record_stale_response

            record_stale_response(surface="column_lineage")
        except Exception:
            pass
        return out

    enqueue_column_lineage_refresh(
        datasource=datasource,
        table_name=table_name,
        connection_id=resolved_cid if resolved_cid != "default" else None,
        columns=list(target_cols),
        columns_key=columns_key,
        env=env,
        ttl_sec=ttl_snap,
        reason="miss",
        background_tasks=background_tasks,
    )
    elapsed = (time.perf_counter() - t0) * 1000.0
    out = _empty_response(table_name, target_cols)
    out["_column_lineage_meta"] = _meta(
        read_mode="deferred",
        refresh_enqueued=True,
        freshness_status="partial",
        lineage_version=1,
        duration_ms=elapsed,
    )
    try:
        from app.telemetry.metrics import record_deferred_response

        record_deferred_response(surface="column_lineage")
    except Exception:
        pass
    return out
