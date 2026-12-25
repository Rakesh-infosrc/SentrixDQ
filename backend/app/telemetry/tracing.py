"""Tracer helpers, Pub/Sub trace carrier merge/extract (W3C tracecontext), worker spans."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext
from contextvars import Token
from typing import Any

logger = logging.getLogger(__name__)


def get_tracer(name: str) -> Any:
    """Return the global tracer (no-op provider when SDK not configured)."""
    try:
        from opentelemetry import trace

        return trace.get_tracer(name)
    except Exception:
        from opentelemetry.trace import NoOpTracerProvider

        return NoOpTracerProvider().get_tracer(name)


def _normalize_pubsub_attr_map(raw: Mapping[Any, Any] | None) -> dict[str, str]:
    if not raw:
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = k.decode("utf-8") if isinstance(k, bytes) else str(k)
        vs = v.decode("utf-8") if isinstance(v, bytes) else str(v)
        out[ks] = vs
    return out


def merge_pubsub_trace_attributes() -> dict[str, str]:
    """
    Attributes to merge into Pub/Sub publishes: correlation id (always) plus W3C trace context when OTEL is on.
    """
    out: dict[str, str] = {}
    try:
        from app.telemetry.correlation import get_correlation_id

        cid = (get_correlation_id() or "").strip()
        if cid:
            out["correlation_id"] = cid[:256]
    except Exception as e:
        logger.debug("[otel] merge correlation_id skipped: %s", e)

    try:
        from app.telemetry.otel_setup import is_otel_enabled

        if not is_otel_enabled():
            return out
        from opentelemetry.propagate import inject

        carrier: dict[str, str] = {}
        inject(carrier)
        if v := carrier.get("traceparent"):
            out["traceparent"] = v[:256]
        if v := carrier.get("tracestate"):
            out["tracestate"] = v[:256]
    except Exception as e:
        logger.debug("[otel] merge_pubsub_trace_attributes skipped: %s", e)
    return out


@contextmanager
def attach_pubsub_consumer_context(message_attributes: Mapping[Any, Any] | None) -> Iterator[None]:
    """
    Restore correlation id from Pub/Sub attributes and continue a distributed trace (W3C) when OTEL is enabled.
    """
    import opentelemetry.context as otel_context
    from opentelemetry.propagate import extract

    from app.telemetry.otel_setup import is_otel_enabled

    attrs = _normalize_pubsub_attr_map(message_attributes)
    cid_token: Token | None = None
    trace_token: Any = None
    try:
        try:
            cid = (attrs.get("correlation_id") or "").strip()
            if cid:
                from app.telemetry.correlation import set_correlation_id

                cid_token = set_correlation_id(cid)
        except Exception as e:
            logger.debug("[otel] correlation restore skipped: %s", e)

        if is_otel_enabled() and attrs:
            carrier: dict[str, str] = {}
            tp = attrs.get("traceparent") or attrs.get("Traceparent")
            if tp:
                carrier["traceparent"] = str(tp)
            ts = attrs.get("tracestate") or attrs.get("Tracestate")
            if ts:
                carrier["tracestate"] = str(ts)
            if carrier:
                try:
                    ctx = extract(carrier)
                    trace_token = otel_context.attach(ctx)
                except Exception as e:
                    logger.debug("[otel] trace extract failed: %s", e)

        yield
    finally:
        if trace_token is not None:
            try:
                otel_context.detach(trace_token)
            except Exception:
                pass
        if cid_token is not None:
            try:
                from app.telemetry.correlation import reset_correlation_id

                reset_correlation_id(cid_token)
            except Exception:
                pass


@contextmanager
def worker_child_span(name: str, **attributes: str) -> Iterator[None]:
    """Small named child span under the current worker span (no-op safe)."""
    tracer = get_tracer("data_sentinel.worker.internal")
    span_attrs = {k: str(v)[:256] for k, v in attributes.items() if v is not None}
    try:
        span_cm = tracer.start_as_current_span(name, attributes=span_attrs)
    except Exception:
        yield
        return
    with span_cm:
        yield


@contextmanager
def worker_process_span(
    *,
    operation_name: str,
    worker_label: str,
    message_attributes: Mapping[Any, Any] | None,
    pubsub_message_id: str | None,
    datasource: str | None,
    refresh_reason: str | None,
) -> Iterator[None]:
    """
    Root span for a Pub/Sub-driven (or CLI) worker unit of work. Records minimal metrics (fail-open).
    """
    from app.telemetry.metrics import record_refresh_total, record_worker_duration_ms, record_worker_job

    attrs = _normalize_pubsub_attr_map(message_attributes)
    t0 = time.perf_counter()
    with attach_pubsub_consumer_context(attrs):
        tracer = get_tracer("data_sentinel.worker")
        span_attrs: dict[str, str] = {}
        if pubsub_message_id:
            span_attrs["messaging.message_id"] = str(pubsub_message_id)[:256]
        if datasource:
            span_attrs["ds.datasource"] = str(datasource)[:128]
        if refresh_reason:
            span_attrs["ds.refresh_reason"] = str(refresh_reason)[:128]
        try:
            span_cm = tracer.start_as_current_span(operation_name, attributes=span_attrs)
        except Exception as e:
            logger.debug("[otel] worker root span skipped: %s", e)
            span_cm = nullcontext()

        with span_cm:
            try:
                yield
            except Exception:
                try:
                    record_worker_job(worker=worker_label, result="error")
                    record_refresh_total(worker=worker_label, result="error")
                except Exception:
                    pass
                raise
            else:
                try:
                    record_worker_job(worker=worker_label, result="ok")
                    record_refresh_total(worker=worker_label, result="ok")
                except Exception:
                    pass
            finally:
                try:
                    record_worker_duration_ms(
                        worker=worker_label,
                        duration_ms=(time.perf_counter() - t0) * 1000.0,
                    )
                except Exception:
                    pass
