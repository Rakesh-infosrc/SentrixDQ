"""
Column lineage refresh: UC ``system.access.column_lineage`` extraction in workers only (Phase 3b).
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_TYPES = frozenset({"column_lineage_refresh"})


@dataclass(frozen=True)
class ColumnLineageRefreshJob:
    datasource: str
    table_name: str
    connection_id: str
    columns: tuple[str, ...]
    columns_key: str
    env: str
    ttl_seconds: int
    reason: str
    lineage_version: int


def normalize_columns_key(columns: list[str]) -> str:
    parts = sorted({(c or "").strip().lower() for c in columns if (c or "").strip()})
    return ",".join(parts)


def parse_column_lineage_refresh_envelope(raw: dict[str, Any]) -> ColumnLineageRefreshJob | None:
    if not isinstance(raw, dict) or raw.get("type") not in _TYPES:
        return None
    ds = (raw.get("datasource") or "").strip().lower()
    table = (raw.get("table_name") or "").strip()
    if not ds or not table:
        return None
    conn = raw.get("connection_id")
    if conn is None or conn == "":
        return None
    conn = str(conn).strip()
    cols_raw = raw.get("columns")
    if isinstance(cols_raw, str):
        cols = [c.strip() for c in cols_raw.split(",") if c.strip()]
    elif isinstance(cols_raw, list):
        cols = [str(c).strip() for c in cols_raw if str(c).strip()]
    else:
        return None
    if not cols:
        return None
    ck = (raw.get("columns_key") or "").strip().lower()
    if not ck:
        ck = normalize_columns_key(cols)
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
    return ColumnLineageRefreshJob(
        datasource=ds,
        table_name=table,
        connection_id=conn,
        columns=tuple(cols),
        columns_key=ck,
        env=env,
        ttl_seconds=ttl,
        reason=reason,
        lineage_version=max(1, lv),
    )


def _compute_column_lineage_uc_sync(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    target_columns: list[str],
) -> dict[str, Any]:
    from app.services.lineage.column_lineage_compute import compute_column_lineage_payload

    return compute_column_lineage_payload(
        datasource=datasource,
        connection_id=connection_id,
        table_name=table_name,
        target_columns=target_columns,
    )


async def execute_column_lineage_refresh_job(
    job: ColumnLineageRefreshJob,
    *,
    refresh_correlation_id: str | None = None,
) -> dict[str, float]:
    import asyncio

    from app.core.container import get_snapshot_repository

    run_id = refresh_correlation_id or str(uuid.uuid4())
    target_list = list(job.columns)
    t0 = time.perf_counter()
    out = await asyncio.to_thread(
        _compute_column_lineage_uc_sync,
        datasource=job.datasource,
        connection_id=job.connection_id,
        table_name=job.table_name,
        target_columns=target_list,
    )
    compute_ms = (time.perf_counter() - t0) * 1000.0
    try:
        from app.telemetry.dashboard_metrics import record_lineage_refresh_complexity, record_lineage_uc_extract_ms
        from app.telemetry.metric_labels import UC_PHASE_COLUMN_LINEAGE, WORKER_COLUMN_LINEAGE

        record_lineage_uc_extract_ms(phase=UC_PHASE_COLUMN_LINEAGE, duration_ms=compute_ms)
        _out_dict = out if isinstance(out, dict) else {}
        cols = _out_dict.get("columns") if isinstance(_out_dict.get("columns"), list) else []
        record_lineage_refresh_complexity(worker=WORKER_COLUMN_LINEAGE, units=float(len(cols)))
    except Exception:
        pass
    if not isinstance(out, dict):
        out = {"table": job.table_name, "columns": []}
    out = dict(out)
    out["lineage_version"] = job.lineage_version

    t1 = time.perf_counter()
    get_snapshot_repository().materialize_column_lineage_snapshot(
        job.datasource,
        job.connection_id,
        job.table_name,
        job.columns_key,
        job.env,
        out,
        ttl_seconds=job.ttl_seconds,
        snapshot_version=job.lineage_version,
        refresh_correlation_id=run_id,
    )
    persist_ms = (time.perf_counter() - t1) * 1000.0
    logger.info(
        "[column_lineage_worker] refresh_complete ds=%s table=%s cols=%s correlation=%s compute_ms=%.1f persist_ms=%.1f",
        job.datasource,
        job.table_name,
        job.columns_key,
        run_id,
        compute_ms,
        persist_ms,
    )
    return {"compute_ms": compute_ms, "persist_ms": persist_ms, "total_ms": (time.perf_counter() - t0) * 1000.0}
