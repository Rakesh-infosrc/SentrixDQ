"""Small Databricks SQL Warehouse client used by the Databricks provider."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Sequence

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.warehouse_telemetry import WarehouseTelemetry

logger = logging.getLogger(__name__)

_POOL_LOCK = threading.Lock()
_POOLS: dict[str, "_PooledConnection"] = {}
_DEFAULT_IDLE_SEC = 300.0


def quote_identifier(name: str) -> str:
    """Quote a Unity Catalog identifier part."""

    clean = str(name).strip()
    if not clean:
        raise ValueError("Identifier part cannot be empty.")
    return f"`{clean.replace('`', '``')}`"


def quote_fqn(*parts: str) -> str:
    return ".".join(quote_identifier(part) for part in parts)


@dataclass(frozen=True)
class DatabricksRow:
    values: dict[str, Any]

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.values)


@dataclass
class _PooledConnection:
    conn: Any
    last_used: float
    pool_key: str
    created_at: float = 0.0


def _pool_key(server_hostname: str, http_path: str, access_token: str) -> str:
    digest = hashlib.sha256(access_token.encode("utf-8")).hexdigest()[:16]
    return f"{server_hostname}|{http_path}|{digest}"


def _pooling_enabled() -> bool:
    try:
        from app.core.config import get_settings

        return bool(getattr(get_settings(), "dq_sql_pool_enabled", True))
    except Exception:
        return True


def _merge_enabled() -> bool:
    try:
        from app.core.config import get_settings

        return bool(getattr(get_settings(), "dq_sql_merge_enabled", True))
    except Exception:
        return True


def merge_enabled() -> bool:
    return _merge_enabled()


class DatabricksSqlClient:
    """Thin wrapper around ``databricks-sql-connector`` with optional connection reuse."""

    def __init__(
        self,
        *,
        server_hostname: str | None = None,
        http_path: str | None = None,
        access_token: str | None = None,
        token_provider: Any = None,
    ) -> None:
        settings = get_databricks_settings()
        self.server_hostname = server_hostname
        self.http_path = http_path
        self.access_token = access_token
        self._token_provider = token_provider
        if not self.server_hostname and not self.http_path and not self.access_token:
            try:
                from app.services.databricks.workspace_identity import (
                    is_workspace_identity_active,
                    resolve_sql_credentials,
                )

                if is_workspace_identity_active():
                    creds = resolve_sql_credentials()
                    self.server_hostname = creds.get("server_hostname")
                    self.http_path = creds.get("http_path")
                    self.access_token = creds.get("access_token")
                    if self._token_provider is None:
                        self._token_provider = lambda: str(
                            resolve_sql_credentials().get("access_token") or ""
                        )
            except Exception:
                pass
        self.server_hostname = self.server_hostname or settings.host
        self.http_path = self.http_path or settings.http_path
        self.access_token = self.access_token or settings.access_token
        self._pool_key = _pool_key(
            str(self.server_hostname or ""),
            str(self.http_path or ""),
            str(self.access_token or ""),
        )

    def validate_configured(self) -> None:
        missing = [
            name
            for name, value in {
                "server_hostname": self.server_hostname,
                "http_path": self.http_path,
                "access_token": self.access_token,
            }.items()
            if not value
        ]
        if missing:
            raise RuntimeError(
                "Databricks SQL warehouse credentials are incomplete for this connection: "
                + ", ".join(missing)
                + ". Save credentials via Integrations (connection-scoped), not global DATABRICKS_* env vars."
            )

    def _open_connection(self) -> Any:
        try:
            from databricks import sql  # type: ignore
        except Exception as exc:
            raise RuntimeError("databricks-sql-connector is required for PLATFORM=databricks") from exc

        if callable(self._token_provider):
            try:
                fresh = self._token_provider()
                if fresh:
                    self.access_token = str(fresh)
            except Exception:
                pass

        WarehouseTelemetry.record_connection_opened()
        return sql.connect(
            server_hostname=self.server_hostname,
            http_path=self.http_path,
            access_token=self.access_token,
        )

    def _acquire_pooled(self) -> Any:
        if not _pooling_enabled():
            return self._open_connection()

        now = time.monotonic()
        with _POOL_LOCK:
            entry = _POOLS.get(self._pool_key)
            token_stale = callable(self._token_provider) and entry is not None and (now - entry.created_at) >= 2400.0
            if entry is not None and not token_stale and (now - entry.last_used) < _DEFAULT_IDLE_SEC:
                try:
                    entry.last_used = now
                    return entry.conn
                except Exception:
                    _POOLS.pop(self._pool_key, None)
            elif entry is not None:
                _POOLS.pop(self._pool_key, None)
                try:
                    entry.conn.close()
                except Exception:
                    pass

            conn = self._open_connection()
            _POOLS[self._pool_key] = _PooledConnection(
                conn=conn, last_used=now, pool_key=self._pool_key, created_at=now
            )
            return conn

    def _release_pooled(self, conn: Any, *, close: bool = False) -> None:
        if not _pooling_enabled() or close:
            try:
                conn.close()
            except Exception:
                pass
            with _POOL_LOCK:
                if _POOLS.get(self._pool_key) and _POOLS[self._pool_key].conn is conn:
                    _POOLS.pop(self._pool_key, None)
            return
        with _POOL_LOCK:
            if self._pool_key in _POOLS:
                _POOLS[self._pool_key].last_used = time.monotonic()

    @contextmanager
    def connect(self) -> Iterator[Any]:
        self.validate_configured()
        conn = self._acquire_pooled()
        try:
            yield conn
        except Exception:
            self._release_pooled(conn, close=True)
            raise
        else:
            self._release_pooled(conn, close=False)

    @staticmethod
    def _is_transient_sql_error(exc: BaseException) -> bool:
        msg = str(exc).lower()
        markers = (
            "invalid sessionhandle",
            "session not found",
            "session closed",
            "connection reset",
            "connection aborted",
            "broken pipe",
            "timed out",
            "read timeout",
            "temporarily unavailable",
            "429",
            "502",
            "503",
            "504",
            "throttl",
        )
        return any(m in msg for m in markers)

    def _evict_pool(self) -> None:
        with _POOL_LOCK:
            entry = _POOLS.pop(self._pool_key, None)
        if entry is not None:
            try:
                entry.conn.close()
            except Exception:
                pass

    def execute(self, statement: str, parameters: Sequence[Any] | None = None) -> None:
        WarehouseTelemetry.record_statement(statement)
        logger.debug("[databricks-sql] execute: %s", statement)
        for attempt in range(2):
            try:
                with self.connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(statement, parameters or ())
                return
            except Exception as exc:
                if attempt == 0 and self._is_transient_sql_error(exc):
                    logger.warning("[databricks-sql] transient error on execute, retrying once: %s", exc)
                    self._evict_pool()
                    time.sleep(0.25)
                    continue
                raise

    def execute_many(self, statements: Iterable[str]) -> None:
        with self.connect() as conn:
            with conn.cursor() as cur:
                for statement in statements:
                    WarehouseTelemetry.record_statement(statement)
                    logger.debug("[databricks-sql] execute_many: %s", statement)
                    cur.execute(statement)

    def fetch_all(
        self,
        statement: str,
        parameters: Sequence[Any] | None = None,
    ) -> list[dict[str, Any]]:
        WarehouseTelemetry.record_statement(statement)
        logger.debug("[databricks-sql] fetch_all: %s", statement)
        for attempt in range(2):
            try:
                with self.connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(statement, parameters or ())
                        rows = cur.fetchall()
                        columns = [col[0] for col in (cur.description or [])]
                return [dict(zip(columns, row)) for row in rows]
            except Exception as exc:
                if attempt == 0 and self._is_transient_sql_error(exc):
                    logger.warning("[databricks-sql] transient error on fetch_all, retrying once: %s", exc)
                    self._evict_pool()
                    time.sleep(0.25)
                    continue
                raise
        return []

    def fetch_one(
        self,
        statement: str,
        parameters: Sequence[Any] | None = None,
    ) -> dict[str, Any] | None:
        rows = self.fetch_all(statement, parameters)
        return rows[0] if rows else None

    def merge_row(
        self,
        fqn: str,
        key_column: str,
        row: dict[str, Any],
        *,
        use_merge: bool | None = None,
    ) -> None:
        """Upsert one row via MERGE (default) or legacy DELETE+INSERT."""
        columns = list(row.keys())
        if use_merge is None:
            use_merge = _merge_enabled()

        if use_merge:
            from app.providers.databricks.sql_merge import build_merge_upsert_sql, merge_row_parameters

            sql = build_merge_upsert_sql(fqn, key_column, columns)
            self.execute(sql, merge_row_parameters(row, columns))
            return

        delete_sql = f"DELETE FROM {fqn} WHERE {quote_identifier(key_column)} = ?"
        column_sql = ", ".join(quote_identifier(c) for c in columns)
        placeholders = ", ".join("?" for _ in columns)
        insert_sql = f"INSERT INTO {fqn} ({column_sql}) VALUES ({placeholders})"
        self.execute(delete_sql, (row[key_column],))
        self.execute(insert_sql, tuple(row[c] for c in columns))

    def ping(self) -> bool:
        row = self.fetch_one("SELECT 1 AS ok")
        return bool(row and int(row.get("ok") or 0) == 1)

    @classmethod
    def close_all_pools(cls) -> None:
        with _POOL_LOCK:
            for entry in list(_POOLS.values()):
                try:
                    entry.conn.close()
                except Exception:
                    pass
            _POOLS.clear()
