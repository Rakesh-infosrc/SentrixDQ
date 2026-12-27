"""
Snapshot-first table lineage resolution for GET /kpi/lineage (Phase 3).

When ``LINEAGE_UC_FALLBACK_ON_GET`` is false: Redis → Firestore ``lineage_snapshots``
→ legacy dashboard_lineage doc → deferred empty; never calls Unity Catalog on the request thread.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.core.container import get_snapshot_repository
from app.cache.lineage_redis_cache import redis_get_lineage_snapshot
from app.services.dashboard_lineage_service import DashboardLineageService

logger = logging.getLogger(__name__)


def _merge_freshness_into_meta(
    base: dict[str, Any],
    snapshot_envelope: dict[str, Any] | None,
    _unused: Any = None,
) -> dict[str, Any]:
    out = dict(base)
    if isinstance(snapshot_envelope, dict):
        if snapshot_envelope.get("updated_at") and "snapshot_updated_at" not in out:
            out["snapshot_updated_at"] = snapshot_envelope.get("updated_at")
        if snapshot_envelope.get("source") and "snapshot_source" not in out:
            out["snapshot_source"] = snapshot_envelope.get("source")
    return out


def _matches(target: str, requested: str) -> bool:
    t = str(target).lower().strip()
    r = str(requested).lower().strip()
    return t == r or t.endswith(f".{r}") or r.endswith(f".{t}")


def _ids_from_legacy_cache(cache_data: dict[str, Any] | None, table_name: str) -> tuple[list[str], list[str], dict[str, Any]]:
    upstream_ids: list[str] = []
    downstream_ids: list[str] = []
    if not cache_data:
        return upstream_ids, downstream_ids, {}
    downstream_ids.extend(cache_data.get("downstream", []) or [])
    dag = cache_data.get("lineage_dag", {}) or {}
    edges = dag.get("edges", []) or []
    if edges:
        upstream_ids.extend([e["source"] for e in edges if _matches(e.get("target", ""), table_name)])
        downstream_ids.extend([e["target"] for e in edges if _matches(e.get("source", ""), table_name)])
    return upstream_ids, downstream_ids, dag if isinstance(dag, dict) else {}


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


def _lineage_meta_bundle(
    *,
    read_mode: str,
    refresh_enqueued: bool,
    freshness_status: str,
    lineage_version: int,
    duration_ms: float,
    snapshot_envelope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base = _meta(
        read_mode=read_mode,
        refresh_enqueued=refresh_enqueued,
        freshness_status=freshness_status,
        lineage_version=lineage_version,
        duration_ms=duration_ms,
    )
    return _merge_freshness_into_meta(base, snapshot_envelope, None)


def enqueue_lineage_table_refresh(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    env: str,
    ttl_sec: int,
    reason: str,
    background_tasks: BackgroundTasks,
    lineage_version: int = 1,
) -> None:
    _ = env
    _ = ttl_sec
    from app.services.dashboard.lineage_refresh_job import (
        dispatch_lineage_table_refresh,
        run_lineage_table_refresh_background,
    )

    dispatch = dispatch_lineage_table_refresh(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        reason=reason,
        lineage_version=lineage_version,
    )
    if dispatch.refresh_mode == "skipped":
        logger.warning("[lineage_serving] skip refresh enqueue (missing connection_id) table=%s", table_name)
        return
    if dispatch.refresh_mode == "pubsub":
        return

    def _bg() -> None:
        if not connection_id:
            return
        run_lineage_table_refresh_background(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
            reason=reason,
            lineage_version=lineage_version,
            refresh_correlation_id="api-bg",
        )

    background_tasks.add_task(_bg)


async def resolve_kpi_table_lineage_no_uc(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """
    Returns upstream_ids, downstream_ids, lineage_dag, pipeline, lineage_cache_hit, _lineage_meta.
    Never calls LineageService / UC on the caller thread.
    """
    t0 = time.perf_counter()
    settings = get_settings()
    env = settings.environment.value
    snapshots = get_snapshot_repository()
    ttl_snap = int(settings.lineage_snapshot_ttl_seconds or snapshots.default_lineage_ttl_sec)

    lineage_cache_service = DashboardLineageService()
    resolved_cid = connection_id
    if resolved_cid == "default":
        resolved_cid = await asyncio.to_thread(lineage_cache_service._get_best_connection_id)
    conn_key = resolved_cid or ""

    def _read_redis() -> dict[str, Any] | None:
        return redis_get_lineage_snapshot(env, datasource, conn_key or None, table_name)

    def _read_fs() -> dict[str, Any] | None:
        return snapshots.read_lineage_snapshot(datasource, conn_key, table_name)

    rpayload = await asyncio.to_thread(_read_redis)
    if rpayload and isinstance(rpayload, dict):
        up = list(rpayload.get("upstream_table_ids") or [])
        down = list(rpayload.get("downstream_table_ids") or [])
        dag = rpayload.get("lineage_dag") if isinstance(rpayload.get("lineage_dag"), dict) else {}
        lv = int(rpayload.get("lineage_version") or 1)
        elapsed = (time.perf_counter() - t0) * 1000.0
        return {
            "upstream_ids": up,
            "downstream_ids": down,
            "lineage_dag": dag,
            "pipeline": rpayload.get("pipeline"),
            "neighbor_stats": dict(rpayload.get("neighbor_stats") or {}),
            "lineage_cache_hit": True,
            "_lineage_meta": _lineage_meta_bundle(
                read_mode="redis",
                refresh_enqueued=False,
                freshness_status="fresh" if (up or down or dag.get("edges")) else "partial",
                lineage_version=lv,
                duration_ms=elapsed,
                snapshot_envelope=None,
            ),
        }

    snap = await asyncio.to_thread(_read_fs)
    if snap:
        snap_version = int(snap.get("snapshot_version") or 1)
        fresh = snapshots.is_lineage_snapshot_fresh(snap, ttl_sec=ttl_snap)
        payload = dict(snap.get("payload") or {})
        up = list(payload.get("upstream_table_ids") or [])
        down = list(payload.get("downstream_table_ids") or [])
        dag = payload.get("lineage_dag") if isinstance(payload.get("lineage_dag"), dict) else {}
        pipeline = payload.get("pipeline")
        lv = int(payload.get("lineage_version") or snap_version)
        partial = not (up or down or (dag.get("edges")))
        if fresh:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return {
                "upstream_ids": up,
                "downstream_ids": down,
                "lineage_dag": dag,
                "pipeline": pipeline,
                "neighbor_stats": dict(payload.get("neighbor_stats") or {}),
                "lineage_cache_hit": True,
                "_lineage_meta": _lineage_meta_bundle(
                    read_mode="snapshot",
                    refresh_enqueued=False,
                    freshness_status="partial" if partial else "fresh",
                    lineage_version=lv,
                    duration_ms=elapsed,
                    snapshot_envelope=snap,
                ),
            }
        elapsed = (time.perf_counter() - t0) * 1000.0
        return {
            "upstream_ids": up,
            "downstream_ids": down,
            "lineage_dag": dag,
            "pipeline": pipeline,
            "neighbor_stats": dict(payload.get("neighbor_stats") or {}),
            "lineage_cache_hit": bool(up or down or dag.get("edges")),
            "_lineage_meta": _lineage_meta_bundle(
                read_mode="stale",
                refresh_enqueued=False,
                freshness_status="stale",
                lineage_version=lv,
                duration_ms=elapsed,
                snapshot_envelope=snap,
            ),
        }

    cache_data = await asyncio.to_thread(lineage_cache_service.get_lineage_for_table, table_name)
    up2, down2, dag2 = _ids_from_legacy_cache(cache_data, table_name)
    if up2 or down2 or (dag2.get("edges")):
        elapsed = (time.perf_counter() - t0) * 1000.0
        return {
            "upstream_ids": list(dict.fromkeys(up2)),
            "downstream_ids": list(dict.fromkeys(down2)),
            "lineage_dag": dag2,
            "pipeline": (cache_data or {}).get("pipeline") if cache_data else None,
            "lineage_cache_hit": bool(cache_data),
            "_lineage_meta": _lineage_meta_bundle(
                read_mode="snapshot",
                refresh_enqueued=False,
                freshness_status="fresh",
                lineage_version=int((cache_data or {}).get("lineage_version") or 1),
                duration_ms=elapsed,
                snapshot_envelope=None,
            ),
        }

    elapsed = (time.perf_counter() - t0) * 1000.0
    return {
        "upstream_ids": [],
        "downstream_ids": [],
        "lineage_dag": {},
        "pipeline": None,
        "lineage_cache_hit": False,
        "_lineage_meta": _lineage_meta_bundle(
            read_mode="empty",
            refresh_enqueued=False,
            freshness_status="missing",
            lineage_version=1,
            duration_ms=elapsed,
            snapshot_envelope=None,
        ),
    }
