"""
Validated, dashboard-friendly metric recording (low-cardinality only).

Call sites should prefer these helpers over raw ``metrics`` calls where labels are user-derived.
"""

from __future__ import annotations

from app.telemetry import metric_labels as ml
from app.telemetry import metrics


def record_refresh_and_queue_publish(*, queue: str, result: str) -> None:
    """Pub/Sub refresh publish: updates ``ds_refresh_published_total`` and ``ds_queue_publish_total``."""
    q = ml.validate_queue(queue)
    r = ml.validate_result(result)
    metrics.record_refresh_published(kind=q, result=r)
    metrics.record_queue_publish_total(queue=q, result=r)


def record_redis_cache_op(
    *,
    surface: str,
    op: str,
    result: str,
    duration_ms: float | None = None,
    payload_bytes: int | None = None,
) -> None:
    """One logical Redis operation (get/set/delete) with optional timing and payload size (SET)."""
    s = ml.validate_surface(surface)
    o = ml.validate_redis_op(op)
    res = ml.validate_result(result)
    metrics.record_redis_op_total(surface=s, op=o, result=res)
    if duration_ms is not None:
        metrics.record_redis_op_duration_ms(surface=s, op=o, duration_ms=float(duration_ms))
    if payload_bytes is not None and o == ml.REDIS_OP_SET:
        metrics.record_redis_payload_bytes(surface=s, byte_len=int(payload_bytes))


def record_lineage_uc_extract_ms(*, phase: str, duration_ms: float) -> None:
    ph = ml.validate_uc_phase(phase)
    metrics.record_lineage_uc_duration_ms(phase=ph, duration_ms=float(duration_ms))


def record_lineage_refresh_complexity(*, worker: str, units: float) -> None:
    w = ml.validate_worker(worker)
    metrics.record_lineage_refresh_units(worker=w, units=float(units))
