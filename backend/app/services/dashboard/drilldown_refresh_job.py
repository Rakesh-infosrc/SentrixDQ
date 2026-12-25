"""
Shared drilldown snapshot refresh execution (Pub/Sub worker + CLI).

Parse JSON envelopes published by ``drilldown_refresh_publish`` and run
``compute_asset_governance_summary`` → Firestore materialize → Redis warm.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_REFRESH_TYPES = frozenset({"drilldown_refresh", "asset_drilldown_refresh", "cache_warmup"})


@dataclass(frozen=True)
class DrilldownRefreshJob:
    datasource: str
    table_name: str
    connection_id: str | None
    env: str
    ttl_seconds: int


def parse_drilldown_refresh_envelope(raw: dict[str, Any]) -> DrilldownRefreshJob | None:
    """Return a job if ``raw`` matches a supported refresh schema; otherwise ``None``."""
    if not isinstance(raw, dict):
        return None
    msg_type = raw.get("type")
    if msg_type not in _REFRESH_TYPES:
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
        ttl = int(raw.get("ttl_seconds") or 120)
    except (TypeError, ValueError):
        ttl = 120
    ttl = max(30, min(ttl, 86_400))
    return DrilldownRefreshJob(
        datasource=ds,
        table_name=table,
        connection_id=conn,
        env=env,
        ttl_seconds=ttl,
    )


async def execute_drilldown_refresh_job(
    job: DrilldownRefreshJob,
    *,
    refresh_correlation_id: str | None = None,
) -> dict[str, float]:
    """
    Run full refresh: warehouse compute → Firestore snapshot → Redis warm.

    Returns timing fields (milliseconds) for telemetry.
    """
    from app.services.dashboard.drilldown_payload_build import build_drilldown_snapshot_payload
    from app.core.container import get_snapshot_repository
    from app.telemetry.drilldown_worker_telemetry import log_worker_refresh_phase, log_worker_refresh_summary

    conn_key = job.connection_id or ""
    run_id = refresh_correlation_id or str(uuid.uuid4())
    t0 = time.perf_counter()
    payload = await build_drilldown_snapshot_payload(
        datasource=job.datasource,
        table_name=job.table_name,
        connection_id=job.connection_id,
    )
    compute_ms = (time.perf_counter() - t0) * 1000.0
    log_worker_refresh_phase(
        logger,
        phase="compute",
        datasource=job.datasource,
        table_name=job.table_name,
        connection_scope=conn_key or "none",
        duration_ms=compute_ms,
        refresh_correlation_id=run_id,
    )

    t1 = time.perf_counter()
    get_snapshot_repository().materialize_drilldown_snapshot(
        job.datasource,
        conn_key,
        job.table_name,
        job.env,
        dict(payload),
        ttl_seconds=job.ttl_seconds,
        snapshot_version=1,
        refresh_correlation_id=run_id,
    )
    persist_ms = (time.perf_counter() - t1) * 1000.0
    log_worker_refresh_phase(
        logger,
        phase="persist",
        datasource=job.datasource,
        table_name=job.table_name,
        connection_scope=conn_key or "none",
        duration_ms=persist_ms,
        refresh_correlation_id=run_id,
    )
    total_ms = (time.perf_counter() - t0) * 1000.0
    log_worker_refresh_summary(
        logger,
        datasource=job.datasource,
        table_name=job.table_name,
        connection_scope=conn_key or "none",
        compute_ms=compute_ms,
        persist_ms=persist_ms,
        total_ms=total_ms,
        refresh_correlation_id=run_id,
    )
    return {"compute_ms": compute_ms, "persist_ms": persist_ms, "total_ms": total_ms}
