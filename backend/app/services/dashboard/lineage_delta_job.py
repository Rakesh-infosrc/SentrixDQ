"""
Incremental lineage delta jobs (Pub/Sub orchestration only; UC execution stays in lineage_refresh_worker).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_TYPES = frozenset({"lineage_delta"})


@dataclass(frozen=True)
class LineageDeltaJob:
    datasource: str
    table_name: str
    connection_id: str | None
    env: str
    ttl_seconds: int
    partition_ids: tuple[str, ...]
    max_hops: int
    lineage_version: int
    change_kind: str


def parse_lineage_delta_envelope(raw: dict[str, Any]) -> LineageDeltaJob | None:
    if not isinstance(raw, dict) or raw.get("type") not in _TYPES:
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
    parts = raw.get("partition_ids")
    if isinstance(parts, list):
        pids = tuple(str(x) for x in parts if x)[:64]
    else:
        pids = ()
    try:
        hops = int(raw.get("max_hops") or 2)
    except (TypeError, ValueError):
        hops = 2
    try:
        lv = int(raw.get("lineage_version") or 1)
    except (TypeError, ValueError):
        lv = 1
    ck = str(raw.get("change_kind") or "unknown").strip() or "unknown"
    return LineageDeltaJob(
        datasource=ds,
        table_name=table,
        connection_id=conn,
        env=env,
        ttl_seconds=ttl,
        partition_ids=pids,
        max_hops=max(1, min(hops, 6)),
        lineage_version=max(1, lv),
        change_kind=ck,
    )


def execute_lineage_delta_job(job: LineageDeltaJob, *, refresh_correlation_id: str | None = None) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.services.lineage.lineage_delta_service import detect_impacted_partitions
    from app.services.lineage.partition_refresh import run_partition_refresh_or_enqueue_full
    from app.telemetry.metrics import record_lineage_delta_duration_ms, record_lineage_delta_job, record_lineage_partition_edges

    settings = get_settings()
    t0 = time.perf_counter()
    if not settings.lineage_delta_enabled:
        record_lineage_delta_job(result="skip")
        record_lineage_delta_duration_ms(duration_ms=(time.perf_counter() - t0) * 1000.0)
        return {"result": "skip"}

    if not job.connection_id:
        record_lineage_delta_job(result="error")
        record_lineage_delta_duration_ms(duration_ms=(time.perf_counter() - t0) * 1000.0)
        return {"result": "error", "reason": "missing_connection_id"}

    impact = detect_impacted_partitions(
        datasource=job.datasource,
        table_name=job.table_name,
        connection_id=job.connection_id,
        change_kind=job.change_kind if job.change_kind in ("metadata", "columns", "invalidation", "unknown") else "unknown",
    )
    pids = list(job.partition_ids) if job.partition_ids else list(impact.get("partition_ids") or [])
    outcome = "ok"
    if impact.get("reason") == "full" or not pids:
        record_lineage_delta_job(result="fallback_full")
        outcome = "fallback_full"
        run_partition_refresh_or_enqueue_full(
            datasource=job.datasource,
            table_name=job.table_name,
            connection_id=job.connection_id,
            env=job.env,
            ttl_seconds=job.ttl_seconds,
            partition_ids=[],
            max_hops=impact.get("max_hops") or job.max_hops,
            lineage_version=job.lineage_version,
        )
        record_lineage_partition_edges(edges=0.0)
    else:
        mode = run_partition_refresh_or_enqueue_full(
            datasource=job.datasource,
            table_name=job.table_name,
            connection_id=job.connection_id,
            env=job.env,
            ttl_seconds=job.ttl_seconds,
            partition_ids=pids,
            max_hops=int(impact.get("max_hops") or job.max_hops),
            lineage_version=job.lineage_version,
        )
        outcome = "ok" if mode == "delta_stub" else "fallback_full"
        record_lineage_delta_job(result=outcome)
        record_lineage_partition_edges(edges=float(len(pids) * max(1, job.max_hops)))

    dur = (time.perf_counter() - t0) * 1000.0
    record_lineage_delta_duration_ms(duration_ms=dur)
    logger.info(
        "[lineage_delta] done table=%s correlation=%s ms=%.1f outcome=%s",
        job.table_name,
        refresh_correlation_id,
        dur,
        outcome,
    )
    return {"result": outcome, "duration_ms": dur}
