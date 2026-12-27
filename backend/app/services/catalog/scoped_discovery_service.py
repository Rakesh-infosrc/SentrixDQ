"""Discover warehouse tables honoring Integrations connection scope."""

from __future__ import annotations

import logging
from typing import Any

from app.services.catalog.connection_scope_filter import (
    _catalogs_from_connection_scope,
    _schema_keys_from_connection_scope,
    filter_discovered_tables_by_connection_scope,
    workspace_native_requires_scope,
)

logger = logging.getLogger(__name__)

_MULTI_DB = frozenset({"snowflake", "databricks", "bigquery"})


def discover_tables_for_connection(
    datasource: str,
    creds: dict[str, Any],
    conn: dict[str, Any],
    *,
    cache_key: str | None = None,
) -> list[dict[str, Any]]:
    """
    Discover tables for a connection, probing only scoped catalogs/schemas when set.
    Always applies connection scope filter on the merged discovery result.
    """
    from app.api.routes_integrations_connections import _discover_tables

    ds = datasource.lower()
    if workspace_native_requires_scope(conn):
        logger.info(
            "[scoped-discovery] workspace-native has no catalog/schema/table scope selected; skipping global scan."
        )
        return []
    scope_enabled = conn.get("scope_enabled", True)
    allowed_dbs = list(conn.get("allowed_databases") or [])
    catalogs = _catalogs_from_connection_scope(conn)
    schema_keys = _schema_keys_from_connection_scope(conn)
    ckey = cache_key or f"{datasource}:{conn.get('id') or ''}"

    tables: list[dict[str, Any]] = []

    if ds == "databricks" and scope_enabled and schema_keys and not allowed_dbs:
        by_catalog: dict[str, list[str]] = {}
        for key in schema_keys:
            parts = [p.strip() for p in str(key).split(".") if p.strip()]
            if len(parts) >= 2:
                cat, sch = parts[0], parts[1]
                by_catalog.setdefault(cat, []).append(sch)
        for cat in sorted(by_catalog):
            for sch in sorted(set(by_catalog[cat])):
                try:
                    discovery = _discover_tables(
                        datasource,
                        creds,
                        sch,
                        database=cat,
                        cache_key=ckey,
                    )
                    tables.extend(discovery.get("tables") or [])
                except Exception as exc:
                    logger.warning(
                        "Scoped discovery failed for %s.%s on %s: %s",
                        cat,
                        sch,
                        datasource,
                        exc,
                    )
    elif ds in _MULTI_DB and scope_enabled and (catalogs or allowed_dbs):
        for db in sorted(set(catalogs) | set(allowed_dbs)):
            try:
                discovery = _discover_tables(
                    datasource,
                    creds,
                    None,
                    database=db,
                    cache_key=ckey,
                )
                tables.extend(discovery.get("tables") or [])
            except Exception as exc:
                logger.warning(
                    "Scoped discovery failed for catalog %s on %s: %s",
                    db,
                    datasource,
                    exc,
                )
    else:
        try:
            discovery = _discover_tables(datasource, creds, None, cache_key=ckey)
            tables = list(discovery.get("tables") or [])
        except Exception as exc:
            logger.warning("Global discovery failed for %s: %s", datasource, exc)
            tables = []

    return filter_discovered_tables_by_connection_scope(tables, conn)
