"""
Bulk table lineage refresh for one integration connection (Phase 2 — BigQuery).

Refreshes many tables via Pub/Sub (one message per table) or inline rate-limited jobs.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from app.services.dashboard.lineage_refresh_job import (
    build_lineage_refresh_job,
    dispatch_lineage_table_refresh,
    run_lineage_refresh_job_sync,
)
from app.services.lineage.extractors.bigquery_table_catalog import (
    TableSource,
    list_bigquery_connection_table_fqns,
)

logger = logging.getLogger(__name__)


@dataclass
class ConnectionLineageRefreshResult:
    datasource: str
    connection_id: str
    source: str
    tables_discovered: int
    tables_queued: int
    tables_published_pubsub: int
    tables_refreshed: int
    tables_failed: int
    refresh_mode: Literal["pubsub", "queued", "mixed", "skipped"]
    errors: list[str] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "datasource": self.datasource,
            "connection_id": self.connection_id,
            "source": self.source,
            "tables_discovered": self.tables_discovered,
            "tables_queued": self.tables_queued,
            "tables_published_pubsub": self.tables_published_pubsub,
            "tables_refreshed": self.tables_refreshed,
            "tables_failed": self.tables_failed,
            "refresh_mode": self.refresh_mode,
            "errors": self.errors[:10],
            "duration_ms": round(self.duration_ms, 1),
        }


def resolve_bigquery_connection_tables(
    connection_id: str,
    *,
    source: TableSource = "config",
    schema_filter: str | None = None,
    max_tables: int | None = None,
) -> list[str]:
    from app.core.config import get_settings

    settings = get_settings()
    cap = int(max_tables or settings.lineage_bq_bulk_max_tables)
    return list_bigquery_connection_table_fqns(
        connection_id,
        source=source,
        schema_filter=schema_filter,
        max_tables=cap,
    )


def execute_bigquery_connection_lineage_refresh(
    connection_id: str,
    *,
    source: TableSource = "config",
    schema_filter: str | None = None,
    max_tables: int | None = None,
    reason: str = "connection_bulk",
    refresh_correlation_id: str = "bq-bulk",
) -> ConnectionLineageRefreshResult:
    from app.core.config import get_settings

    settings = get_settings()
    t0 = time.perf_counter()
    conn = (connection_id or "").strip()
    if not conn:
        return ConnectionLineageRefreshResult(
            datasource="bigquery",
            connection_id="",
            source=source,
            tables_discovered=0,
            tables_queued=0,
            tables_published_pubsub=0,
            tables_refreshed=0,
            tables_failed=0,
            refresh_mode="skipped",
            errors=["connection_id is required"],
        )

    try:
        tables = resolve_bigquery_connection_tables(
            conn,
            source=source,
            schema_filter=schema_filter,
            max_tables=max_tables,
        )
    except Exception as e:
        logger.warning("[lineage_bulk] table discovery failed connection=%s: %s", conn, e)
        return ConnectionLineageRefreshResult(
            datasource="bigquery",
            connection_id=conn,
            source=source,
            tables_discovered=0,
            tables_queued=0,
            tables_published_pubsub=0,
            tables_refreshed=0,
            tables_failed=0,
            refresh_mode="skipped",
            errors=[str(e)],
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )

    delay_sec = max(0.0, float(settings.lineage_bq_bulk_delay_seconds))
    pubsub_count = 0
    refreshed = 0
    failed = 0
    errors: list[str] = []
    modes_seen: set[str] = set()

    for idx, table_name in enumerate(tables):
        dispatch = dispatch_lineage_table_refresh(
            datasource="bigquery",
            table_name=table_name,
            connection_id=conn,
            reason=reason,
        )
        modes_seen.add(dispatch.refresh_mode)

        if dispatch.refresh_mode == "pubsub":
            pubsub_count += 1
            try:
                from app.telemetry.dashboard_metrics import record_lineage_refresh_complexity
                from app.telemetry.metric_labels import WORKER_LINEAGE

                record_lineage_refresh_complexity(worker=WORKER_LINEAGE, units=1.0)
            except Exception:
                pass
            continue

        if dispatch.refresh_mode != "queued":
            failed += 1
            if len(errors) < 10:
                errors.append(f"{table_name}: refresh skipped ({dispatch.refresh_mode})")
            continue

        job = build_lineage_refresh_job(
            datasource="bigquery",
            table_name=table_name,
            connection_id=conn,
            reason=reason,
        )
        try:
            run_lineage_refresh_job_sync(
                job,
                refresh_correlation_id=f"{refresh_correlation_id}-{idx}",
            )
            refreshed += 1
            try:
                from app.telemetry.dashboard_metrics import record_lineage_refresh_complexity
                from app.telemetry.metric_labels import WORKER_LINEAGE

                record_lineage_refresh_complexity(worker=WORKER_LINEAGE, units=1.0)
            except Exception:
                pass
        except Exception as e:
            failed += 1
            logger.warning("[lineage_bulk] table refresh failed %s: %s", table_name, e)
            if len(errors) < 10:
                errors.append(f"{table_name}: {e}")
            try:
                from app.telemetry.dashboard_metrics import record_lineage_refresh_complexity
                from app.telemetry.metric_labels import WORKER_LINEAGE

                record_lineage_refresh_complexity(worker=WORKER_LINEAGE, units=1.0)
            except Exception:
                pass

        if delay_sec > 0 and idx < len(tables) - 1:
            time.sleep(delay_sec)

    if modes_seen == {"pubsub"}:
        mode: Literal["pubsub", "queued", "mixed", "skipped"] = "pubsub"
    elif modes_seen == {"queued"} or (modes_seen <= {"queued"} and refreshed > 0):
        mode = "queued"
    elif "pubsub" in modes_seen and ("queued" in modes_seen or refreshed > 0):
        mode = "mixed"
    else:
        mode = "skipped" if not tables else "queued"

    result = ConnectionLineageRefreshResult(
        datasource="bigquery",
        connection_id=conn,
        source=source,
        tables_discovered=len(tables),
        tables_queued=len(tables),
        tables_published_pubsub=pubsub_count,
        tables_refreshed=refreshed,
        tables_failed=failed,
        refresh_mode=mode,
        errors=errors,
        duration_ms=(time.perf_counter() - t0) * 1000.0,
    )
    logger.info(
        "[lineage_bulk] complete connection=%s discovered=%s pubsub=%s refreshed=%s failed=%s mode=%s ms=%.1f",
        conn,
        result.tables_discovered,
        pubsub_count,
        refreshed,
        failed,
        mode,
        result.duration_ms,
    )
    return result
