"""
OTLP (gRPC) exporter configuration — env resolution, safe construction, collector probes.

Used by ``otel_setup`` and by ``scripts/otel_collector_smoke_test.py``. All helpers are fail-open.
"""

from __future__ import annotations

import logging
import os
import socket
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_OTLP_GRPC_PORT = 4317


def _first_env(*names: str) -> str | None:
    for n in names:
        v = (os.getenv(n) or "").strip()
        if v:
            return v
    return None


def otlp_insecure() -> bool:
    return (os.getenv("OTEL_EXPORTER_OTLP_INSECURE") or "false").strip().lower() in ("1", "true", "yes", "on")


def otlp_grpc_trace_endpoint() -> str | None:
    """gRPC target for traces (OTLP). Honors signal-specific env then generic endpoint."""
    return _first_env("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT")


def otlp_grpc_metrics_endpoint() -> str | None:
    """gRPC target for metrics (OTLP). Honors signal-specific env then generic endpoint."""
    return _first_env("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT")


def parse_otlp_grpc_host_port(endpoint: str) -> tuple[str, int]:
    """
    Parse ``host:port`` or ``http(s)://host:port`` for TCP reachability checks.
    Default port 4317 when omitted.
    """
    e = (endpoint or "").strip()
    for prefix in ("https://", "http://"):
        if e.lower().startswith(prefix):
            e = e[len(prefix) :]
    if "/" in e:
        e = e.split("/", 1)[0]
    if not e:
        return "127.0.0.1", _DEFAULT_OTLP_GRPC_PORT
    if ":" in e:
        host, port_s = e.rsplit(":", 1)
        try:
            return host.strip(), int(port_s.strip())
        except ValueError:
            return e.strip(), _DEFAULT_OTLP_GRPC_PORT
    return e.strip(), _DEFAULT_OTLP_GRPC_PORT


def probe_otlp_grpc_tcp(endpoint: str, *, timeout_sec: float = 3.0) -> tuple[bool, str]:
    """
    Best-effort TCP connect to OTLP gRPC host:port. Does not validate TLS or OTLP protocol.
    Returns (ok, detail_message).
    """
    try:
        host, port = parse_otlp_grpc_host_port(endpoint)
        with socket.create_connection((host, port), timeout=timeout_sec):
            pass
        return True, f"tcp_ok {host}:{port}"
    except OSError as e:
        return False, f"tcp_failed {endpoint!r}: {e}"


@dataclass(frozen=True)
class OtlpGrpcExporterParams:
    endpoint: str
    insecure: bool


def build_otlp_span_exporter_safe(params: OtlpGrpcExporterParams) -> tuple[Any | None, str | None]:
    """
    Construct ``OTLPSpanExporter`` or return (None, error). Never raises.
    """
    try:
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

        exp = OTLPSpanExporter(endpoint=params.endpoint, insecure=params.insecure)
        return exp, None
    except Exception as e:
        return None, str(e)


def export_smoke_span(*, endpoint: str, insecure: bool, service_name: str = "data-sentinel-otel-smoke") -> tuple[bool, str]:
    """
    Export a single minimal span via OTLP gRPC (verifies exporter + collector path). Fail-open.
    """
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=insecure)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        tracer = trace.get_tracer(__name__)
        with tracer.start_as_current_span("otel.smoke"):
            pass
        provider.force_flush(timeout_millis=5000)
        provider.shutdown()
        return True, "span_export_ok"
    except Exception as e:
        return False, f"span_export_failed: {e}"


def redact_endpoint_for_logs(endpoint: str) -> str:
    """Avoid logging userinfo if present in URL (rare for OTLP)."""
    s = endpoint.strip()
    if "@" in s and "://" in s:
        try:
            scheme, rest = s.split("://", 1)
            if "@" in rest:
                hostpart = rest.split("@", 1)[-1]
                return f"{scheme}://***@{hostpart}"
        except Exception:
            pass
    return s
