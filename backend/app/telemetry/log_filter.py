"""Enrich log records with trace + correlation context (OpenTelemetry + correlation id)."""

from __future__ import annotations

import logging


class TelemetryContextFilter(logging.Filter):
    """Sets ``trace_id``, ``span_id``, ``correlation_id`` on the record for JSON formatter."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            from app.telemetry.correlation import get_correlation_id

            record.correlation_id = get_correlation_id()
        except Exception:
            record.correlation_id = None

        record.trace_id = None
        record.span_id = None
        try:
            from app.telemetry.otel_setup import is_otel_enabled

            if not is_otel_enabled():
                return True
            from opentelemetry import trace

            span = trace.get_current_span()
            sc = span.get_span_context() if span is not None else None
            if sc is not None and getattr(sc, "is_valid", False):
                record.trace_id = format(sc.trace_id, "032x")
                record.span_id = format(sc.span_id, "016x")
        except Exception:
            pass
        return True
