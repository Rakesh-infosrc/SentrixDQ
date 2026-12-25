"""OpenTelemetry baseline (tracing + minimal metrics). Feature-flagged via ``OTEL_ENABLED``."""

from app.telemetry.otel_setup import (
    attach_telemetry_logging_filter,
    init_opentelemetry,
    is_otel_enabled,
    shutdown_opentelemetry,
)

__all__ = [
    "attach_telemetry_logging_filter",
    "init_opentelemetry",
    "is_otel_enabled",
    "shutdown_opentelemetry",
]
