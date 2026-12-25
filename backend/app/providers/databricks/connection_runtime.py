"""Resolve per-connection Databricks SQL runtime (catalog + warehouse client)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

from app.providers.databricks.connection_registry import (
    get_connection_metadata,
    sql_client_for_connection,
)
from app.providers.databricks.sql_client import DatabricksSqlClient, quote_fqn

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConnectionRuntime:
    connection_id: str
    datasource: str
    catalog_name: str
    client: DatabricksSqlClient


def parse_table_fqn(table_name: str) -> tuple[str | None, str | None, str]:
    """Split a Unity Catalog table reference into catalog, schema, and table."""
    parts = [p.strip() for p in str(table_name or "").split(".") if p.strip()]
    if len(parts) >= 3:
        return parts[0], parts[1], parts[-1]
    if len(parts) == 2:
        return None, parts[0], parts[1]
    return None, None, parts[0] if parts else ""


def _resolve_connection_id(
    connection_id: str | None,
    datasource: str,
    *,
    table_name: str | None = None,
) -> str:
    if connection_id:
        return connection_id

    if table_name:
        try:
            from app.services.config_store import load_table_config

            cfg = load_table_config(datasource, table_name)
            cid = getattr(cfg, "connection_id", None) if cfg else None
            if cid:
                return str(cid)
        except Exception as exc:
            logger.debug("connection resolve via table config failed: %s", exc)

    raise RuntimeError(
        f"connection_id is required for Databricks persistence "
        f"(datasource={datasource}, table_name={table_name or 'n/a'})"
    )


@lru_cache(maxsize=32)
def _cached_runtime(connection_id: str, datasource: str) -> ConnectionRuntime:
    doc = get_connection_metadata(connection_id, datasource)
    catalog = str(doc.get("catalog_name") or "").strip()
    if not catalog:
        raise RuntimeError(f"Connection {connection_id} is missing catalog_name")
    client = sql_client_for_connection(connection_id, datasource)
    return ConnectionRuntime(
        connection_id=connection_id,
        datasource=datasource,
        catalog_name=catalog,
        client=client,
    )


def resolve_connection_runtime(
    connection_id: str | None,
    datasource: str,
    *,
    table_name: str | None = None,
) -> ConnectionRuntime:
    """Return catalog + SQL client for the onboarded connection."""
    cid = _resolve_connection_id(connection_id, datasource, table_name=table_name)
    return _cached_runtime(cid, datasource.lower())


def results_fqn(runtime: ConnectionRuntime, schema: str, table: str) -> str:
    return quote_fqn(runtime.catalog_name, schema, table)


def clear_runtime_cache() -> None:
    _cached_runtime.cache_clear()
