from __future__ import annotations

from typing import Any


def table_fqn_from_row(row: dict[str, Any]) -> str:
    db = (row.get("catalog") or row.get("database") or "").strip()
    sch = (row.get("schema") or "").strip()
    raw = (
        row.get("qualified_name")
        or row.get("table_name")
        or row.get("name")
        or ""
    )
    raw = str(raw).strip()
    if not raw:
        return ""
    if raw.count(".") >= 2:
        return raw
    leaf = raw.split(".")[-1]
    if db and sch:
        return f"{db}.{sch}.{leaf}"
    if sch:
        return f"{sch}.{leaf}"
    return raw


def normalize_table_scope_value(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parts = [p.strip() for p in raw.split(".") if p.strip()]
    if len(parts) >= 5 and parts[0:2] == parts[2:4]:
        return ".".join([parts[0], parts[1], parts[-1]])
    return ".".join(parts) if parts else raw


def _catalogs_from_connection_scope(conn: dict[str, Any]) -> list[str]:
    """Catalog/database names to probe when discovering tables for a scoped connection."""
    allowed_dbs = list(conn.get("allowed_databases") or [])
    if allowed_dbs:
        return allowed_dbs
    if not conn.get("scope_enabled", True):
        return []
    catalogs: set[str] = set()
    for key in conn.get("allowed_schemas") or []:
        key = str(key).strip()
        if "." in key:
            catalogs.add(key.split(".", 1)[0])
    for fqn in conn.get("allowed_tables") or []:
        parts = [p.strip() for p in normalize_table_scope_value(fqn).split(".") if p.strip()]
        if len(parts) >= 3:
            catalogs.add(parts[0])
    return sorted(catalogs)


def _schema_keys_from_connection_scope(conn: dict[str, Any]) -> list[str]:
    keys: set[str] = set()
    for key in conn.get("allowed_schemas") or []:
        key = str(key).strip()
        if key:
            keys.add(key)
    for fqn in conn.get("allowed_tables") or []:
        parts = [p.strip() for p in normalize_table_scope_value(fqn).split(".") if p.strip()]
        if len(parts) >= 3:
            keys.add(f"{parts[0]}.{parts[1]}")
    return sorted(keys)


def _norm_key(value: str) -> str:
    return str(value or "").strip().lower()


def _row_matches_connection_scope(row: dict[str, Any], conn: dict[str, Any]) -> bool:
    scope_enabled = conn.get("scope_enabled", True)
    allowed_dbs = {_norm_key(d) for d in (conn.get("allowed_databases") or []) if _norm_key(d)}
    allowed_schemas = {_norm_key(s) for s in (conn.get("allowed_schemas") or []) if _norm_key(s)}
    allowed_tables = {
        normalize_table_scope_value(t).lower()
        for t in (conn.get("allowed_tables") or [])
        if normalize_table_scope_value(t)
    }

    if not scope_enabled or (not allowed_dbs and not allowed_schemas and not allowed_tables):
        return True

    db = (row.get("catalog") or row.get("database") or "").strip()
    sch = (row.get("schema") or "").strip()
    schema_key = f"{db}.{sch}" if db and sch else (sch or db)
    fqn = table_fqn_from_row(row).lower()

    if allowed_dbs and _norm_key(db) in allowed_dbs:
        return True
    if allowed_schemas and (
        _norm_key(schema_key) in allowed_schemas or _norm_key(sch) in allowed_schemas
    ):
        return True
    if allowed_tables and fqn in allowed_tables:
        return True
    return False


def _row_from_table_fqn(fqn: str) -> dict[str, Any]:
    parts = [p.strip() for p in fqn.split(".") if p.strip()]
    if len(parts) >= 3:
        return {"qualified_name": fqn, "database": parts[0], "schema": parts[1], "table_name": parts[-1]}
    if len(parts) == 2:
        return {"qualified_name": fqn, "database": "default", "schema": parts[0], "table_name": parts[1]}
    return {"qualified_name": fqn, "database": "default", "schema": "default", "table_name": parts[0] if parts else fqn}


def is_table_in_connection_scope(table_fqn: str, conn: dict[str, Any]) -> bool:
    if not table_fqn or not conn:
        return True
    return _row_matches_connection_scope(_row_from_table_fqn(table_fqn), conn)


def workspace_native_requires_scope(conn: dict[str, Any] | None) -> bool:
    """True when workspace-native has scoped visibility on with no catalog/schema/table selected yet."""
    if not conn or str(conn.get("id") or "") != "workspace-native":
        return False
    if not conn.get("scope_enabled", True):
        return False
    return not (
        list(conn.get("allowed_databases") or [])
        or list(conn.get("allowed_schemas") or [])
        or list(conn.get("allowed_tables") or [])
    )


def filter_discovered_tables_by_connection_scope(
    tables: list[dict[str, Any]],
    conn: dict[str, Any],
    *,
    extra_catalogs: set[str] | None = None,
    extra_schema_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Apply Integrations connection scope (allowed_databases / allowed_schemas / allowed_tables).
    Mirrors logic in routes_integrations_connections.get_visible_tables.
    """
    scoped_conn = dict(conn)
    if extra_catalogs:
        scoped_conn["allowed_databases"] = sorted(
            set(scoped_conn.get("allowed_databases") or []) | set(extra_catalogs)
        )
    if extra_schema_keys:
        scoped_conn["allowed_schemas"] = sorted(
            set(scoped_conn.get("allowed_schemas") or []) | set(extra_schema_keys)
        )

    scope_enabled = scoped_conn.get("scope_enabled", True)
    has_scope = bool(
        scoped_conn.get("allowed_databases")
        or scoped_conn.get("allowed_schemas")
        or scoped_conn.get("allowed_tables")
    )
    if not scope_enabled or not has_scope:
        return tables

    return [t for t in tables if _row_matches_connection_scope(t, scoped_conn)]


def filter_inventory_rows_by_connection_scope(
    rows: list[dict[str, Any]],
    conn: dict[str, Any],
) -> list[dict[str, Any]]:
    """Filter persisted catalog_inventory documents using connection scope."""
    scope_enabled = conn.get("scope_enabled", True)
    has_scope = bool(
        conn.get("allowed_databases") or conn.get("allowed_schemas") or conn.get("allowed_tables")
    )
    if not scope_enabled or not has_scope:
        return rows

    return [row for row in rows if _row_matches_connection_scope(row, conn)]
