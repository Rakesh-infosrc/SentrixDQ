from __future__ import annotations

import asyncio
import json
import logging
import sys
import traceback
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings


class SuppressShutdownErrorsFilter(logging.Filter):
    """Filter out CancelledError and KeyboardInterrupt during server shutdown so they don't log noisy tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not isinstance(record.exc_info, tuple) or len(record.exc_info) < 1:
            return True
        exc_type = record.exc_info[0]
        if exc_type is not None and issubclass(exc_type, (asyncio.CancelledError, KeyboardInterrupt)):
            return False
        return True


class JsonFormatter(logging.Formatter):
    """Simple structured (JSON) log formatter."""

    def __init__(self, *, service: str, environment: str) -> None:
        super().__init__()
        self._service = service
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": self._service,
            "environment": self._environment,
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
        }

        if record.exc_info:
            payload["exception"] = (
                "".join(traceback.format_exception(*record.exc_info)).strip()
            )

        for key in (
            "correlation_id",
            "trace_id",
            "span_id",
            "worker_name",
            "refresh_type",
            "queue_name",
            "refresh_result",
            "cache_layer",
            "freshness_status",
            "cache_hit",
        ):
            v = getattr(record, key, None)
            if v is not None and v != "":
                payload[key] = v

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Configure structured logging for the app and Uvicorn."""

    root = logging.getLogger()

    # Avoid duplicate handlers (common with reloaders).
    root.handlers.clear()

    # Set root logger to INFO (was ERROR) to see discovery logs
    root.setLevel(logging.INFO)

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setLevel(logging.INFO)  # Show INFO and above
    handler.addFilter(SuppressShutdownErrorsFilter())
    formatter = JsonFormatter(
        service=settings.service_name,
        environment=settings.environment.value,
    )
    handler.setFormatter(formatter)
    root.addHandler(handler)

    # Let Uvicorn loggers propagate to root so they use our handler/formatter.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(logging.INFO)  # Show INFO from Uvicorn
        logger.addFilter(SuppressShutdownErrorsFilter())

    # Silence verbose per-chunk SQL connector / HTTP client INFO logs to reduce stdout I/O overhead.
    for noisy_logger in (
        "databricks.sql",
        "databricks.sql.auth",
        "databricks.sql.backend",
        "urllib3",
        "httpx",
        "httpcore",
    ):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

