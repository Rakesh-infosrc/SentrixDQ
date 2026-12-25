"""Structured logs for dashboard lineage extraction (grep ``[extraction_perf]``)."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def log_extraction_perf(
    lg: logging.Logger,
    *,
    scope: str,
    outcome: str,
    duration_ms: float,
    refresh_source: str,
    dashboards_scanned: int = 0,
    tables_touched: int = 0,
    connections_scanned: int = 0,
    firestore_writes: int | None = None,
    widgets_processed: int | None = None,
    errors: int = 0,
    table_name: str | None = None,
    **extra: Any,
) -> None:
    msg = (
        f"[extraction_perf] scope={scope} outcome={outcome} duration_ms={duration_ms:.1f} "
        f"refresh_source={refresh_source} dashboards_scanned={dashboards_scanned} "
        f"tables_touched={tables_touched} connections_scanned={connections_scanned} errors={errors}"
    )
    if table_name:
        msg += f" table={table_name!r}"
    if firestore_writes is not None:
        msg += f" firestore_writes={firestore_writes}"
    if widgets_processed is not None:
        msg += f" widgets_processed={widgets_processed}"
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        msg += f" {k}={v}"
    lg.info(msg)
