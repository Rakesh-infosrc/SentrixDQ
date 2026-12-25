"""
Structured logs for drilldown snapshot refresh workers (Pub/Sub / Cloud Run).

Designed for log-based metrics (Cloud Logging queries) and future OpenTelemetry export.
"""

from __future__ import annotations

import logging
from typing import Any


def log_worker_refresh_phase(
    lg: logging.Logger,
    *,
    phase: str,
    datasource: str,
    table_name: str,
    connection_scope: str,
    duration_ms: float,
    refresh_correlation_id: str | None = None,
    **extra: Any,
) -> None:
    """``phase`` ∈ compute|persist (extend as needed)."""
    parts = [
        "[drilldown_worker]",
        f"phase={phase}",
        f"datasource={datasource}",
        f"table={table_name!r}",
        f"conn={connection_scope!r}",
        f"duration_ms={duration_ms:.1f}",
    ]
    if refresh_correlation_id:
        parts.append(f"correlation_id={refresh_correlation_id!r}")
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        parts.append(f"{k}={v}")
    lg.info(" ".join(parts))


def log_worker_pubsub_message(
    lg: logging.Logger,
    *,
    event: str,
    message_id: str | None,
    delivery_attempt: int | None = None,
    ack: bool | None = None,
    error: str | None = None,
    worker_name: str | None = None,
    queue_name: str | None = None,
    refresh_type: str | None = None,
    **extra: Any,
) -> None:
    parts = ["[drilldown_worker_pubsub]", f"event={event}"]
    if message_id:
        parts.append(f"pubsub_message_id={message_id!r}")
    if delivery_attempt is not None:
        parts.append(f"delivery_attempt={delivery_attempt}")
    if ack is not None:
        parts.append(f"ack={ack}")
    if error:
        parts.append(f"error={error!r}")
    for k in sorted(extra.keys()):
        v = extra[k]
        if v is None:
            continue
        parts.append(f"{k}={v}")
    log_extras: dict[str, Any] = {}
    if worker_name:
        log_extras["worker_name"] = str(worker_name)[:128]
    if queue_name:
        log_extras["queue_name"] = str(queue_name)[:128]
    if refresh_type:
        log_extras["refresh_type"] = str(refresh_type)[:64]
    else:
        log_extras["refresh_type"] = "pubsub"
    log_extras["refresh_result"] = str(event)[:64]
    if ack is False:
        lg.warning(" ".join(parts), extra=log_extras)
    else:
        lg.info(" ".join(parts), extra=log_extras)


def log_worker_refresh_summary(
    lg: logging.Logger,
    *,
    datasource: str,
    table_name: str,
    connection_scope: str,
    compute_ms: float,
    persist_ms: float,
    total_ms: float,
    refresh_correlation_id: str | None = None,
) -> None:
    parts = [
        "[drilldown_worker]",
        "event=refresh_complete",
        f"datasource={datasource}",
        f"table={table_name!r}",
        f"conn={connection_scope!r}",
        f"compute_ms={compute_ms:.1f}",
        f"persist_ms={persist_ms:.1f}",
        f"total_ms={total_ms:.1f}",
    ]
    if refresh_correlation_id:
        parts.append(f"correlation_id={refresh_correlation_id!r}")
    lg.info(" ".join(parts))
