"""
Lineage refresh job: Unity Catalog extraction + snapshot materialization (workers / background only).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

logger = logging.getLogger(__name__)

RefreshMode = Literal["pubsub", "queued", "inline", "skipped"]

_LINEAGE_TYPES = frozenset({"lineage_refresh"})


@dataclass(frozen=True)
class LineageRefreshJob:
    datasource: str
    table_name: str
    connection_id: str | None
    env: str
    ttl_seconds: int
    reason: str
    lineage_version: int


def parse_lineage_refresh_envelope(raw: dict[str, Any]) -> LineageRefreshJob | None:
    if not isinstance(raw, dict) or raw.get("type") not in _LINEAGE_TYPES:
        return None
    ds = (raw.get("datasource") or "").strip().lower()
    table = (raw.get("table_name") or "").strip()
    if not ds or not table:
        return None
    conn = raw.get("connection_id")
    if conn is None or conn == "":
        conn = None
    else:
        conn = str(conn).strip() or None
    env = (raw.get("env") or "").strip() or "DEV"
    try:
        ttl = int(raw.get("ttl_seconds") or 600)
    except (TypeError, ValueError):
        ttl = 600
    ttl = max(60, min(ttl, 86_400))
    reason = str(raw.get("reason") or "unknown").strip() or "unknown"
    try:
        lv = int(raw.get("lineage_version") or 1)
    except (TypeError, ValueError):
        lv = 1
    return LineageRefreshJob(
        datasource=ds,
        table_name=table,
        connection_id=conn,
        env=env,
        ttl_seconds=ttl,
        reason=reason,
        lineage_version=max(1, lv),
    )


@dataclass(frozen=True)
class LineageRefreshDispatchResult:
    refresh_mode: RefreshMode
    message_id: str | None = None


def build_lineage_refresh_job(
    *,
    datasource: str,
    table_name: str,
    connection_id: str,
    reason: str,
    lineage_version: int = 1,
    ttl_seconds: int | None = None,
    env: str | None = None,
) -> LineageRefreshJob:
    from app.core.config import get_settings
    from app.core.container import get_snapshot_repository

    settings = get_settings()
    snapshots = get_snapshot_repository()
    ttl = int(ttl_seconds or settings.lineage_snapshot_ttl_seconds or snapshots.default_lineage_ttl_sec)
    return LineageRefreshJob(
        datasource=(datasource or "").strip().lower(),
        table_name=table_name.strip(),
        connection_id=(connection_id or "").strip() or None,
        env=(env or settings.environment.value),
        ttl_seconds=max(60, min(ttl, 86_400)),
        reason=(reason or "unknown").strip() or "unknown",
        lineage_version=max(1, int(lineage_version)),
    )


def run_lineage_refresh_job_sync(
    job: LineageRefreshJob,
    *,
    refresh_correlation_id: str = "inline",
) -> dict[str, float]:
    """Blocking provider refresh (CLI, BackgroundTasks fallback, or ?wait=true)."""
    return asyncio.run(
        execute_lineage_refresh_job(job, refresh_correlation_id=refresh_correlation_id)
    )


def dispatch_lineage_table_refresh(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    reason: str,
    lineage_version: int = 1,
) -> LineageRefreshDispatchResult:
    """
    Choose refresh transport without executing extraction.

    - ``pubsub``: message published (worker consumes).
    - ``queued``: caller should run ``run_lineage_refresh_job_sync`` in a background task.
    - ``skipped``: missing connection_id or fallback disabled with no Pub/Sub.
    """
    from app.core.config import get_settings
    from app.services.dashboard.lineage_refresh_publish import publish_lineage_refresh_request

    conn = (connection_id or "").strip() or None
    if not conn:
        return LineageRefreshDispatchResult(refresh_mode="skipped")

    settings = get_settings()
    job = build_lineage_refresh_job(
        datasource=datasource,
        table_name=table_name,
        connection_id=conn,
        reason=reason,
        lineage_version=lineage_version,
    )

    message_id: str | None = None
    if settings.lineage_refresh_use_pubsub:
        message_id = publish_lineage_refresh_request(
            datasource=job.datasource,
            table_name=job.table_name,
            connection_id=job.connection_id,
            env=job.env,
            ttl_seconds=job.ttl_seconds,
            reason=job.reason,
            lineage_version=job.lineage_version,
        )
        if message_id:
            return LineageRefreshDispatchResult(refresh_mode="pubsub", message_id=message_id)

    if not settings.lineage_refresh_allow_background_fallback:
        logger.info(
            "[lineage_refresh] skipped (no pubsub, fallback disabled) ds=%s table=%s",
            job.datasource,
            job.table_name,
        )
        return LineageRefreshDispatchResult(refresh_mode="skipped")

    return LineageRefreshDispatchResult(refresh_mode="queued")


def _compute_lineage_payload_sync(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Provider-based table lineage extraction (warehouse-agnostic)."""
    from app.services.lineage.lineage_orchestration_service import LineageOrchestrationService
    from app.services.lineage.request_lineage_cache import request_lineage_cache_scope

    orch = LineageOrchestrationService()
    with request_lineage_cache_scope():
        return orch.compute_snapshot_payload(
            datasource=datasource,
            connection_id=connection_id,
            table_name=table_name,
            extras=extras,
        )


async def execute_lineage_refresh_job(
    job: LineageRefreshJob,
    *,
    refresh_correlation_id: str | None = None,
) -> dict[str, float]:
    import asyncio

    from app.services.dashboard_lineage_service import DashboardLineageService
    from app.core.container import get_snapshot_repository

    if not job.connection_id:
        raise ValueError("lineage_refresh requires connection_id")
    conn_key = job.connection_id
    run_id = refresh_correlation_id or str(uuid.uuid4())
    t0 = time.perf_counter()
    extras: dict[str, Any] = {"max_depth": 3}
    if job.datasource in ("bigquery", "bq"):
        from app.services.lineage.extractors.bigquery_pipeline import bq_lineage_extras_from_connection

        extras.update(bq_lineage_extras_from_connection(conn_key))

    payload = await asyncio.to_thread(
        _compute_lineage_payload_sync,
        datasource=job.datasource,
        connection_id=conn_key,
        table_name=job.table_name,
        extras=extras,
    )
    neighbor_ids = list(
        set(
            list(payload.get("upstream_table_ids") or [])
            + list(payload.get("downstream_table_ids") or [])
        )
    )
    if neighbor_ids:
        from app.services.dashboard.lineage_neighbor_stats import bulk_neighbor_stats

        payload["neighbor_stats"] = await asyncio.to_thread(bulk_neighbor_stats, neighbor_ids)
    compute_ms = (time.perf_counter() - t0) * 1000.0
    try:
        from app.telemetry.dashboard_metrics import record_lineage_refresh_complexity, record_lineage_uc_extract_ms
        from app.telemetry.metric_labels import UC_PHASE_TABLE_LINEAGE, WORKER_LINEAGE

        record_lineage_uc_extract_ms(phase=UC_PHASE_TABLE_LINEAGE, duration_ms=compute_ms)  # metric name legacy
        dag = payload.get("lineage_dag") if isinstance(payload.get("lineage_dag"), dict) else {}
        edges = dag.get("edges") if isinstance(dag, dict) else []
        n_edges = len(edges) if isinstance(edges, list) else 0
        record_lineage_refresh_complexity(worker=WORKER_LINEAGE, units=float(n_edges))
    except Exception:
        pass

    t1 = time.perf_counter()
    get_snapshot_repository().materialize_lineage_snapshot(
        job.datasource,
        conn_key,
        job.table_name,
        job.env,
        dict(payload),
        ttl_seconds=job.ttl_seconds,
        snapshot_version=job.lineage_version,
        refresh_correlation_id=run_id,
        last_refresh_reason=job.reason,
    )
    try:
        dash = DashboardLineageService()
        dash.save_technical_lineage(
            job.table_name,
            {
                "upstream": payload.get("upstream_table_ids") or [],
                "downstream": payload.get("downstream_table_ids") or [],
                "pipeline": payload.get("pipeline"),
                "lineage_dag": payload.get("lineage_dag") or {},
            },
        )
    except Exception as e:
        logger.warning("[lineage_refresh] dashboard lineage mirror failed: %s", e)

    persist_ms = (time.perf_counter() - t1) * 1000.0
    logger.info(
        "[lineage_worker] refresh_complete ds=%s table=%s correlation=%s compute_ms=%.1f persist_ms=%.1f reason=%s",
        job.datasource,
        job.table_name,
        run_id,
        compute_ms,
        persist_ms,
        job.reason,
    )
    try:
        from app.services.dashboard.business_tab_serving import warm_business_tabs_redis

        warm_business_tabs_redis(
            datasource=job.datasource,
            table_name=job.table_name,
            connection_id=job.connection_id,
        )
    except Exception as e:
        logger.debug("[lineage_worker] business tab redis warm skipped: %s", e)
    return {"compute_ms": compute_ms, "persist_ms": persist_ms, "total_ms": (time.perf_counter() - t0) * 1000.0}


def run_lineage_table_refresh_background(
    *,
    datasource: str,
    table_name: str,
    connection_id: str,
    reason: str,
    lineage_version: int = 1,
    refresh_correlation_id: str = "api-bg",
    run_databricks_dashboard_scan: bool = False,
    run_bigquery_business_scan: bool = False,
) -> None:
    """Execute provider refresh inline; optional dashboard/business-impact scan after."""
    job = build_lineage_refresh_job(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        reason=reason,
        lineage_version=lineage_version,
    )
    try:
        run_lineage_refresh_job_sync(job, refresh_correlation_id=refresh_correlation_id)
    except Exception as e:
        logger.warning(
            "[lineage_refresh] inline background refresh failed ds=%s table=%s: %s",
            job.datasource,
            job.table_name,
            e,
        )
        return

    ds = (job.datasource or "").strip().lower()
    if run_databricks_dashboard_scan and ds == "databricks":
        try:
            from app.services.dashboard_lineage_service import lineage_sync_service

            asyncio.run(
                lineage_sync_service.refresh_single_table(
                    job.datasource, job.table_name, job.connection_id
                )
            )
        except Exception as e:
            logger.warning("[lineage_refresh] databricks dashboard scan failed: %s", e)
    elif run_bigquery_business_scan and ds in ("bigquery", "bq"):
        try:
            from app.services.dashboard_lineage_service import lineage_sync_service

            asyncio.run(
                lineage_sync_service.refresh_single_table(
                    job.datasource, job.table_name, job.connection_id
                )
            )
        except Exception as e:
            logger.warning("[lineage_refresh] bigquery business-impact scan failed: %s", e)
