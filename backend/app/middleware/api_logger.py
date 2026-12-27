"""
API request/response tracking middleware.

Tracks all API calls in memory for the /admin/api-calls endpoint.
Does not log to console to avoid noise.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

import logging
logger = logging.getLogger(__name__)

# Paths excluded from ds_api_request_total (health, docs, Prometheus scrape).
_OTEL_SKIP_API_METRIC_PATHS = frozenset(
    {
        "/health",
        "/api/health",
        "/health/ge",
        "/api/health/ge",
        "/metrics",
        "/docs",
        "/openapi.json",
        "/redoc",
    }
)


def _record_api_metrics(method: str, path: str, status_code: int | None) -> None:
    if path in _OTEL_SKIP_API_METRIC_PATHS:
        return
    try:
        from app.telemetry.metrics import record_api_request

        code = int(status_code) if status_code is not None else 500
        record_api_request(method=method, status_code=code)
    except Exception:
        pass


# In-memory buffer for recent API calls (last 1000 calls)
_api_calls_buffer: deque = deque(maxlen=1000)


@dataclass
class ApiCallRecord:
    """Record of an API call."""
    timestamp: str
    method: str
    path: str
    query_params: str
    status_code: int | None
    duration_ms: float
    client_ip: str
    error: str | None = None


def get_recent_api_calls(limit: int = 100) -> list[dict]:
    """Get recent API calls from the buffer."""
    return [
        {
            "timestamp": call.timestamp,
            "method": call.method,
            "path": call.path,
            "query_params": call.query_params,
            "status_code": call.status_code,
            "duration_ms": round(call.duration_ms, 2),
            "client_ip": call.client_ip,
            "error": call.error,
        }
        for call in list(_api_calls_buffer)[-limit:]
    ]


_SENSITIVE_QUERY_KEYS = frozenset(
    {"token", "access_token", "secret", "password", "api_key", "routing_key", "authorization", "key"}
)


def _redact_query_params(query_params: Any) -> str:
    if not query_params:
        return ""
    try:
        items = query_params.multi_items() if hasattr(query_params, "multi_items") else []
        if items:
            cleaned = [
                f"{k}={'***' if str(k).lower() in _SENSITIVE_QUERY_KEYS else v}"
                for k, v in items
            ]
            return "&".join(cleaned)
    except Exception:
        pass
    return str(query_params)


class ApiLoggerMiddleware(BaseHTTPMiddleware):
    """Middleware to log API request/response details."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start_time = time.time()
        
        # Extract request details (do this early to avoid issues during shutdown)
        try:
            method = request.method
            path = request.url.path
            query_params = _redact_query_params(request.query_params)
            client_ip = request.client.host if request.client else "unknown"
            timestamp = datetime.now(timezone.utc).isoformat()
        except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
            # If we're already shutting down, just re-raise
            raise
        
        # Process request (no console logging)
        status_code: int | None = None
        error: str | None = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            duration_ms = (time.time() - start_time) * 1000
            
            # Store in buffer (for /admin/api-calls endpoint)
            # Only store if buffer is available (handle shutdown gracefully)
            try:
                logger.info(f"API: {method} {path} - {status_code} ({duration_ms:.2f}ms)")
                _api_calls_buffer.append(
                    ApiCallRecord(
                        timestamp=timestamp,
                        method=method,
                        path=path,
                        query_params=query_params,
                        status_code=status_code,
                        duration_ms=duration_ms,
                        client_ip=client_ip,
                        error=None,
                    )
                )
            except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
                # During shutdown, ignore buffer errors
                pass
            except Exception:
                # Ignore any other buffer errors (e.g., during shutdown)
                pass

            _record_api_metrics(method, path, status_code)

            return response
        except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
            # Don't track shutdown interrupts - just re-raise immediately
            raise
        except Exception as e:
            # Only track non-shutdown errors
            if isinstance(e, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            
            duration_ms = (time.time() - start_time) * 1000
            error = str(e)
            logger.error(f"API ERROR: {method} {path} - {error}")
            
            # Store error in buffer (for /admin/api-calls endpoint)
            # Only store if buffer is available (handle shutdown gracefully)
            try:
                _api_calls_buffer.append(
                    ApiCallRecord(
                        timestamp=timestamp,
                        method=method,
                        path=path,
                        query_params=query_params,
                        status_code=None,
                        duration_ms=duration_ms,
                        client_ip=client_ip,
                        error=error,
                    )
                )
            except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
                # During shutdown, ignore buffer errors
                pass
            except Exception:
                # Ignore any other buffer errors (e.g., during shutdown)
                pass

            _record_api_metrics(method, path, None)

            raise
