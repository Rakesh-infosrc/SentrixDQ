"""
OpenTelemetry SDK initialization (traces + minimal metrics).

* Disabled unless ``OTEL_ENABLED`` is ``true`` / ``1`` / ``on``.
* Fail-open: import errors, exporter misconfig, or network issues never crash startup.
* Call ``shutdown_opentelemetry`` on app shutdown to flush spans.

OTLP gRPC endpoints (see also ``app.telemetry.exporters``):

* ``OTEL_EXPORTER_OTLP_ENDPOINT`` — default for traces and metrics when signal-specific URLs are unset.
* ``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`` — optional override for traces only.
* ``OTEL_EXPORTER_OTLP_METRICS_ENDPOINT`` — optional override for metrics only.
* ``OTEL_EXPORTER_OTLP_INSECURE`` — ``true`` for plaintext gRPC (typical local collector).
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_initialized: bool = False


def is_otel_enabled() -> bool:
    v = (os.getenv("OTEL_ENABLED") or "").strip().lower()
    if v in ("0", "false", "no", "off", ""):
        return False
    return v in ("1", "true", "yes", "on")


def _service_name() -> str:
    return (os.getenv("OTEL_SERVICE_NAME") or "data-sentinel-api").strip()


def _deployment_environment() -> str:
    return (os.getenv("OTEL_ENVIRONMENT") or os.getenv("ENVIRONMENT") or "DEV").strip()


def _trace_sample_ratio() -> float:
    raw = (os.getenv("OTEL_TRACE_SAMPLE_RATIO") or "1.0").strip()
    try:
        r = float(raw)
    except ValueError:
        return 1.0
    return max(0.0, min(1.0, r))


def attach_telemetry_logging_filter() -> None:
    """Attach ``TelemetryContextFilter`` to the root logger (idempotent). Safe when OTEL is disabled."""
    try:
        from app.telemetry.log_filter import TelemetryContextFilter

        root = logging.getLogger()
        if not any(isinstance(f, TelemetryContextFilter) for f in root.filters):
            root.addFilter(TelemetryContextFilter())
    except Exception as e:
        logger.debug("[otel] logging filter not attached: %s", e)


def init_opentelemetry(*, service_name: str | None = None, deployment_environment: str | None = None) -> bool:
    """
    Configure global TracerProvider + optional MeterProvider + logging enrichment.

    Returns True if OTEL was enabled and core tracing initialized.
    """
    global _initialized
    if _initialized:
        return True
    if not is_otel_enabled():
        logger.info("[otel] OpenTelemetry disabled (OTEL_ENABLED not set to true).")
        return False

    try:
        from opentelemetry import metrics, trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBasedTraceIdRatio
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    except ImportError as e:
        logger.warning("[otel] OpenTelemetry packages not installed: %s", e)
        return False

    svc = service_name or _service_name()
    dep_env = deployment_environment or _deployment_environment()
    resource = Resource.create(
        {
            "service.name": svc,
            "deployment.environment": dep_env,
        }
    )

    ratio = _trace_sample_ratio()
    sampler = ParentBasedTraceIdRatio(ratio)

    provider = TracerProvider(resource=resource, sampler=sampler)
    trace.set_tracer_provider(provider)

    from app.telemetry.exporters import (
        otlp_grpc_metrics_endpoint,
        otlp_grpc_trace_endpoint,
        otlp_insecure,
        redact_endpoint_for_logs,
    )

    trace_endpoint = otlp_grpc_trace_endpoint()
    metrics_endpoint = otlp_grpc_metrics_endpoint()
    insecure = otlp_insecure()

    if trace_endpoint:
        try:
            span_exporter = OTLPSpanExporter(endpoint=trace_endpoint, insecure=insecure)
            provider.add_span_processor(BatchSpanProcessor(span_exporter))
            logger.info(
                "[otel] OTLP trace exporter configured endpoint=%s",
                redact_endpoint_for_logs(trace_endpoint),
            )
        except Exception as e:
            logger.warning("[otel] OTLP trace exporter failed (traces may be dropped): %s", e)
    else:
        logger.info("[otel] OTLP trace endpoint unset; spans processed without OTLP export.")

    try:
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter

        if metrics_endpoint:
            metric_exporter = OTLPMetricExporter(endpoint=metrics_endpoint, insecure=insecure)
            reader = PeriodicExportingMetricReader(metric_exporter, export_interval_millis=30000)
            meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
            metrics.set_meter_provider(meter_provider)
            logger.info(
                "[otel] OTLP metrics exporter configured endpoint=%s",
                redact_endpoint_for_logs(metrics_endpoint),
            )
    except Exception as e:
        logger.warning("[otel] metrics exporter not configured: %s", e)

    try:
        from app.telemetry.metrics import init_metrics

        init_metrics()
    except Exception as e:
        logger.debug("[otel] metrics instruments init: %s", e)

    _initialized = True
    logger.info("[otel] OpenTelemetry initialized service=%s env=%s sample_ratio=%s", svc, dep_env, ratio)
    return True


def shutdown_opentelemetry() -> None:
    """Flush providers on shutdown; never raises."""
    global _initialized
    if not _initialized:
        return
    try:
        from opentelemetry import metrics, trace

        tp = trace.get_tracer_provider()
        if hasattr(tp, "force_flush"):
            tp.force_flush(timeout_millis=5000)
        if hasattr(tp, "shutdown"):
            tp.shutdown()
    except Exception as e:
        logger.debug("[otel] tracer shutdown: %s", e)
    try:
        from opentelemetry import metrics

        mp = metrics.get_meter_provider()
        if hasattr(mp, "force_flush"):
            mp.force_flush(timeout_millis=5000)
        if hasattr(mp, "shutdown"):
            mp.shutdown()
    except Exception as e:
        logger.debug("[otel] meter shutdown: %s", e)
    _initialized = False
