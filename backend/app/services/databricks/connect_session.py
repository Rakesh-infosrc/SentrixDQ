"""Databricks Connect Spark session manager (Phase 2a foundation).

Lazy-connects to Databricks Spark compute when ``DQ_SPARK_EXECUTION_ENABLED`` is true.
SQL Warehouse paths are unchanged; this module is only used by ``SparkExecutionEngine``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from app.core.config import Settings, get_settings
from app.services.integrations.databricks import normalize_databricks_payload

logger = logging.getLogger(__name__)

_DEFAULT_SESSION_TTL_SECONDS = 900


class DatabricksConnectError(RuntimeError):
    """Raised when Connect session creation or health check fails."""


@dataclass
class _SessionEntry:
    spark: Any
    connection_id: str
    created_at: float
    last_used_at: float


def _normalize_host(host: str) -> str:
    h = host.strip()
    if not h:
        return h
    if not h.startswith("http"):
        h = f"https://{h}"
    parsed = urlparse(h)
    return f"{parsed.scheme}://{parsed.netloc}"


def _load_connection_credentials(connection_id: str) -> dict[str, Any]:
    from app.providers.databricks.connection_registry import resolve_connection_credentials

    return normalize_databricks_payload(dict(resolve_connection_credentials(connection_id)))


def _has_spark_compute_config(creds: dict[str, Any]) -> bool:
    """True when credentials include enough data to open a Connect session."""
    host = creds.get("server_hostname") or creds.get("host")
    token = creds.get("access_token") or creds.get("token")
    if not host or not token:
        return False
    cluster_id = (creds.get("cluster_id") or creds.get("cluster") or "").strip()
    if cluster_id:
        return True
    # Serverless Connect: host + token only (validated in workspace POC).
    serverless = creds.get("serverless")
    if serverless is False and not cluster_id:
        return False
    return True


def _health_check(spark: Any) -> None:
    spark.range(1).count()


def _create_remote_spark(creds: dict[str, Any]) -> Any:
    try:
        from databricks.connect import DatabricksSession  # type: ignore
    except ImportError as exc:
        raise DatabricksConnectError(
            "databricks-connect is not installed. "
            "Install the package version that matches your Databricks Runtime."
        ) from exc

    host = _normalize_host(str(creds.get("server_hostname") or creds.get("host") or ""))
    token = str(creds.get("access_token") or creds.get("token") or "")
    cluster_id = str(creds.get("cluster_id") or creds.get("cluster") or "").strip()

    if not host or not token:
        raise DatabricksConnectError("Missing workspace host or access token for Databricks Connect.")

    builder = DatabricksSession.builder.remote(host=host, token=token)

    if cluster_id:
        if hasattr(builder, "clusterId"):
            builder = builder.clusterId(cluster_id)
        elif hasattr(builder, "cluster_id"):
            builder = builder.cluster_id(cluster_id)
        else:
            raise DatabricksConnectError(
                "Installed databricks-connect does not support cluster_id configuration."
            )
    else:
        serverless_flag = creds.get("serverless", True)
        if serverless_flag is not False:
            if hasattr(builder, "serverless"):
                builder = builder.serverless(True)
            elif hasattr(builder, "enableServerless"):
                builder = builder.enableServerless(True)

    try:
        spark = builder.getOrCreate()
    except Exception as exc:
        raise DatabricksConnectError(f"Failed to create Databricks Connect session: {exc}") from exc

    try:
        _health_check(spark)
    except Exception as exc:
        raise DatabricksConnectError(f"Connect session health check failed: {exc}") from exc

    logger.info(
        "Databricks Connect session ready (cluster_id=%s, serverless=%s)",
        cluster_id or None,
        not bool(cluster_id),
    )
    return spark


class DatabricksConnectSessionManager:
    """Thread-safe cache of Databricks Connect ``SparkSession`` objects per connection."""

    def __init__(self, *, session_ttl_seconds: int = _DEFAULT_SESSION_TTL_SECONDS) -> None:
        self._session_ttl_seconds = session_ttl_seconds
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionEntry] = {}

    def is_enabled(self, settings: Settings | None = None) -> bool:
        settings = settings or get_settings()
        return bool(getattr(settings, "dq_spark_execution_enabled", False))

    def has_compute_config(self, connection_id: str) -> bool:
        try:
            creds = _load_connection_credentials(connection_id)
        except Exception:
            return False
        return _has_spark_compute_config(creds)

    def get_session(self, connection_id: str, *, settings: Settings | None = None) -> Any:
        settings = settings or get_settings()
        if not self.is_enabled(settings):
            raise DatabricksConnectError(
                "Spark execution is disabled (DQ_SPARK_EXECUTION_ENABLED=false)."
            )

        ttl = int(getattr(settings, "dq_spark_session_ttl_seconds", self._session_ttl_seconds) or self._session_ttl_seconds)
        max_attempts = int(getattr(settings, "dq_spark_session_retries", 2) or 2)

        now = time.time()
        with self._lock:
            entry = self._sessions.get(connection_id)
            if entry is not None:
                if now - entry.last_used_at <= ttl:
                    entry.last_used_at = now
                    return entry.spark
                self._evict_entry(connection_id, entry)

        creds = _load_connection_credentials(connection_id)
        if not _has_spark_compute_config(creds):
            raise DatabricksConnectError(
                f"Connection {connection_id!r} is missing Spark compute configuration "
                "(cluster_id or serverless Connect)."
            )

        spark = self._create_with_retries(creds, max_attempts=max_attempts)
        with self._lock:
            self._sessions[connection_id] = _SessionEntry(
                spark=spark,
                connection_id=connection_id,
                created_at=now,
                last_used_at=now,
            )
        return spark

    def _create_with_retries(self, creds: dict[str, Any], *, max_attempts: int) -> Any:
        last_exc: BaseException | None = None
        attempts = max(1, max_attempts)
        for attempt in range(attempts):
            try:
                return _create_remote_spark(creds)
            except DatabricksConnectError as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    delay = 0.5 * (attempt + 1)
                    logger.warning(
                        "Connect session attempt %d/%d failed; retrying in %.1fs: %s",
                        attempt + 1,
                        attempts,
                        delay,
                        exc,
                    )
                    time.sleep(delay)
        assert last_exc is not None
        raise last_exc

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def get_session_stats(self) -> dict[str, dict[str, float | str]]:
        """Snapshot of cached sessions for health checks and leak detection."""
        now = time.time()
        with self._lock:
            return {
                connection_id: {
                    "age_seconds": round(now - entry.created_at, 1),
                    "idle_seconds": round(now - entry.last_used_at, 1),
                }
                for connection_id, entry in self._sessions.items()
            }

    def cleanup_expired(self, *, settings: Settings | None = None) -> int:
        """Evict sessions past TTL. Returns number of sessions closed."""
        settings = settings or get_settings()
        ttl = int(getattr(settings, "dq_spark_session_ttl_seconds", self._session_ttl_seconds) or self._session_ttl_seconds)
        now = time.time()
        evicted = 0
        with self._lock:
            expired = [
                cid
                for cid, entry in self._sessions.items()
                if now - entry.last_used_at > ttl
            ]
            for cid in expired:
                entry = self._sessions.pop(cid, None)
                if entry is not None:
                    self._evict_entry(cid, entry)
                    evicted += 1
        return evicted

    def _evict_entry(self, connection_id: str, entry: _SessionEntry) -> None:
        self._sessions.pop(connection_id, None)
        try:
            if hasattr(entry.spark, "stop"):
                entry.spark.stop()
        except Exception:
            logger.debug("Failed to stop evicted Connect session for %s", connection_id, exc_info=True)

    def invalidate(self, connection_id: str | None = None) -> None:
        with self._lock:
            if connection_id is None:
                keys = list(self._sessions.keys())
            else:
                keys = [connection_id]
            for key in keys:
                entry = self._sessions.pop(key, None)
                if entry is not None:
                    self._evict_entry(key, entry)

    def close_all(self) -> None:
        self.invalidate(None)


_manager: DatabricksConnectSessionManager | None = None
_manager_lock = threading.Lock()


def get_connect_session_manager() -> DatabricksConnectSessionManager:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                settings = get_settings()
                ttl = int(getattr(settings, "dq_spark_session_ttl_seconds", _DEFAULT_SESSION_TTL_SECONDS))
                _manager = DatabricksConnectSessionManager(session_ttl_seconds=ttl)
    return _manager


def reset_connect_session_manager() -> None:
    """Test helper: close sessions and drop singleton."""
    global _manager
    with _manager_lock:
        if _manager is not None:
            _manager.close_all()
            _manager = None
