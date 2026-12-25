"""Centralized cache key builders — no hardcoded key strings in stores."""

from __future__ import annotations

import hashlib


def _norm_ds(datasource: str) -> str:
    return (datasource or "").strip().lower() or "unknown"


def _norm_conn(connection_id: str | None) -> str:
    v = (connection_id or "").strip()
    return v if v else "none"


def _norm_table(table_name: str) -> str:
    return (table_name or "").strip()


def _norm_env(env: str) -> str:
    return (env or "").strip().upper() or "DEV"


def connections_list(datasource: str) -> str:
    return f"connections:list:{_norm_ds(datasource)}"


def connections_list_cached(datasource: str, *, include_scope: bool = False) -> str:
    """Key used by connections_store.list_connections (basic vs scope suffix)."""
    suffix = "scope" if include_scope else "basic"
    return f"{connections_list(datasource)}:{suffix}"


def connection(datasource: str, connection_id: str) -> str:
    return f"connection:{_norm_ds(datasource)}:{connection_id.strip()}"


def catalog(connection_id: str) -> str:
    return f"catalog:{connection_id.strip()}"


def catalog_tables(connection_id: str, datasource: str, scope_hash: str = "") -> str:
    base = f"catalog:tables:{connection_id.strip()}:{_norm_ds(datasource)}"
    return f"{base}:{scope_hash}" if scope_hash else base


def catalog_summary(connection_id: str, datasource: str, scope_hash: str = "") -> str:
    base = f"catalog:summary:{connection_id.strip()}:{_norm_ds(datasource)}"
    return f"{base}:{scope_hash}" if scope_hash else base


def rules(env: str, datasource: str, table_name: str, connection_id: str | None) -> str:
    return f"rules:{_norm_env(env)}:{_norm_ds(datasource)}:{_norm_table(table_name)}:{_norm_conn(connection_id)}"


def table_config(env: str, datasource: str, table_name: str, connection_id: str | None) -> str:
    return (
        f"table_config:{_norm_env(env)}:{_norm_ds(datasource)}:"
        f"{_norm_table(table_name)}:{_norm_conn(connection_id)}"
    )


def table_config_doc(env: str, datasource: str, table_name: str, connection_id: str | None) -> str:
    """Raw store document (config_json wrapper) — separate from validated TableConfig cache."""
    return (
        f"table_config_doc:{_norm_env(env)}:{_norm_ds(datasource)}:"
        f"{_norm_table(table_name)}:{_norm_conn(connection_id)}"
    )


def schedule(datasource: str, table_name: str, connection_id: str | None) -> str:
    return f"schedule:{_norm_ds(datasource)}:{_norm_table(table_name)}:{_norm_conn(connection_id)}"


def schedules_list(connection_id: str) -> str:
    return f"schedules:list:{connection_id.strip()}"


def execution_summary(connection_id: str, table_name: str) -> str:
    return f"execution_summary:{connection_id.strip()}:{_norm_table(table_name)}"


def execution_history(connection_id: str, table_name: str, limit: int) -> str:
    return f"execution_history:{connection_id.strip()}:{_norm_table(table_name)}:{int(limit)}"


def dashboard_overview(scope_hash: str) -> str:
    return f"dashboard:overview:{scope_hash}"


def dashboard_governance(scope_hash: str) -> str:
    return f"dashboard:governance:{scope_hash}"


def discovery(connection_id: str, database: str, schema: str) -> str:
    db = (database or "").strip().lower()
    sch = (schema or "").strip().lower()
    return f"discovery:{connection_id.strip()}:{db}:{sch}"


def scope(connection_id: str) -> str:
    return f"scope:{connection_id.strip()}"


def configured_tables_list(env: str, datasource: str) -> str:
    return f"configured_tables:{_norm_env(env)}:{_norm_ds(datasource)}"


def user_scope_hash(allowed_connections: list[str] | None = None, allowed_tables: list[str] | None = None) -> str:
    """Low-cardinality hash for RBAC-scoped cache keys."""
    parts = sorted(allowed_connections or []) + sorted(allowed_tables or [])
    if not parts:
        return "all"
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
    return digest
