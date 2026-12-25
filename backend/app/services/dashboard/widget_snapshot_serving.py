"""
Shared dashboard widget snapshot serving helpers (HTTP transport + observability).

Firestore persistence stays in ``firestore_dashboard_widget_snapshots_store``; this module
standardizes ``_meta`` and ``[widget_perf]`` so widget routes do not diverge.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any


def compute_snapshot_age_ms(updated_at_iso: str | None) -> float | None:
    """Milliseconds since Firestore ``updated_at`` on the snapshot document."""
    if not updated_at_iso or not isinstance(updated_at_iso, str):
        return None
    try:
        ts = datetime.fromisoformat(updated_at_iso.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts).total_seconds() * 1000.0
    except Exception:
        return None


def build_widget_serving_meta(
    *,
    read_mode: str,
    snapshot_version: int,
    snapshot_age_ms: float | None,
    connection_scope_key: str,
    ttl_seconds: int,
    updated_at: str = "",
) -> dict[str, Any]:
    """
    Canonical transport ``_meta`` for snapshot-first widgets.

    ``updated_at`` is the persisted snapshot document timestamp when ``read_mode`` is
    ``snapshot``; empty string on ``live`` (no persisted read yet for this response).
    """
    return {
        "read_mode": read_mode,
        "snapshot_version": int(snapshot_version),
        "snapshot_age_ms": snapshot_age_ms,
        "updated_at": updated_at,
        "ttl_seconds": int(ttl_seconds),
        "connection_scope_key": connection_scope_key,
    }


def log_widget_perf(
    lg: logging.Logger,
    *,
    widget: str,
    read_mode: str,
    duration_ms: float,
    snapshot_version: int,
    user_id: str,
    scope_key: str,
    ttl_seconds: int,
    snapshot_age_ms: float | None = None,
    **extra: Any,
) -> None:
    """Single structured prefix for dashboard widget latency / snapshot mode (parse in log stack)."""
    msg = (
        f"[widget_perf] widget={widget} read_mode={read_mode} duration_ms={duration_ms:.1f} "
        f"snapshot_version={snapshot_version} ttl_seconds={ttl_seconds} user_id={user_id} scope={scope_key}"
    )
    if snapshot_age_ms is not None:
        msg += f" snapshot_age_ms={snapshot_age_ms:.1f}"
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        msg += f" {k}={v}"
    lg.info(msg)


def log_shell_perf(
    lg: logging.Logger,
    *,
    duration_ms: float,
    user_id: str,
    scope_key: str,
) -> None:
    """Bootstrap path latency; pair with widget ``[widget_perf]`` in log analytics."""
    lg.info(
        "[shell_perf] duration_ms=%.1f user_id=%s scope=%s",
        duration_ms,
        user_id,
        scope_key,
    )


def log_drilldown_perf(
    lg: logging.Logger,
    *,
    endpoint: str,
    read_mode: str,
    duration_ms: float,
    snapshot_version: int,
    ttl_seconds: int,
    user_id: str,
    datasource: str,
    table_name: str,
    snapshot_age_ms: float | None = None,
    tab: str | None = None,
    cache_hit: bool | None = None,
    **extra: Any,
) -> None:
    """Structured drilldown / read-model latency (parse with ``[drilldown_perf]``).

    Pair with ``[snapshot_invalidate]`` (see ``snapshot_invalidation``) for freshness audits.
    """
    msg = (
        f"[drilldown_perf] endpoint={endpoint} read_mode={read_mode} duration_ms={duration_ms:.1f} "
        f"snapshot_version={snapshot_version} ttl_seconds={ttl_seconds} user_id={user_id} "
        f"datasource={datasource} table={table_name!r}"
    )
    if snapshot_age_ms is not None:
        msg += f" snapshot_age_ms={snapshot_age_ms:.1f}"
    if tab:
        msg += f" tab={tab}"
    if cache_hit is not None:
        msg += f" cache_hit={cache_hit}"
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        msg += f" {k}={v}"
    lg.info(msg)
    try:
        from app.telemetry.metrics import record_drilldown_read_mode

        record_drilldown_read_mode(endpoint=endpoint, read_mode=read_mode)
    except Exception:
        pass
