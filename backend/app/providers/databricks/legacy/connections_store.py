"""Databricks connections store — local registry + Delta-backed scopes."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.control_plane_store import (
    bootstrap_delete_connection,
    bootstrap_get_connection,
    bootstrap_list_connections,
    catalog_for_connection,
    legacy_scope_from_doc,
    read_scope_delta,
    registry_put_connection,
    write_connection_delta,
    write_scope_delta,
)
from app.providers.databricks.provisioner import (
    catalog_name_for_connection,
    provision_catalog_with_connection_credentials,
)

_DEFAULT_SCOPE: dict[str, Any] = {
    "scope_enabled": True,
    "allowed_databases": [],
    "allowed_schemas": [],
    "allowed_tables": [],
    "allowed_dashboards": [],
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_doc(doc: dict[str, Any], *, include_scope: bool = False) -> dict[str, Any]:
    parsed = {
        "id": doc.get("id"),
        "datasource": doc.get("datasource"),
        "connection_name": doc.get("connection_name"),
        "environment": doc.get("environment"),
        "region": doc.get("region"),
        "description": doc.get("description"),
        "owner_team": doc.get("owner_team"),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "last_tested_at": doc.get("last_tested_at"),
        "test_status": doc.get("test_status", "not_tested"),
        "test_error": doc.get("test_error"),
        "test_latency_ms": doc.get("test_latency_ms"),
        "is_active": doc.get("is_active", False),
        "inventory_table_count": doc.get("inventory_table_count", 0),
        "catalog_table_count": doc.get("catalog_table_count", 0),
        "catalog_last_discovered_at": doc.get("catalog_last_discovered_at"),
        "catalog_scan_status": doc.get("catalog_scan_status", "idle"),
        "created_by": doc.get("created_by"),
        "storage_mode": doc.get("storage_mode", "managed"),
        "s3_root": doc.get("s3_root"),
        "catalog_name": doc.get("catalog_name"),
    }
    if include_scope:
        datasource = str(doc.get("datasource") or "databricks")
        connection_id = str(doc.get("id") or "")
        if connection_id:
            scope = _resolve_scope(connection_id, datasource, doc)
            parsed.update(scope)
    return parsed


def _scope_from_delta_doc(scope_doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "scope_enabled": scope_doc.get("scope_enabled", True),
        "allowed_databases": list(scope_doc.get("allowed_databases") or []),
        "allowed_schemas": list(scope_doc.get("allowed_schemas") or []),
        "allowed_tables": list(scope_doc.get("allowed_tables") or []),
        "allowed_dashboards": list(scope_doc.get("allowed_dashboards") or []),
    }


def _resolve_scope(
    connection_id: str,
    datasource: str,
    registry_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read scope from Delta; one-time migrate legacy JSON scope if present."""
    catalog = str((registry_doc or {}).get("catalog_name") or "") or catalog_for_connection(connection_id) or ""
    if catalog:
        scope_doc = read_scope_delta(connection_id, catalog)
        if scope_doc:
            return _scope_from_delta_doc(scope_doc)
        legacy = legacy_scope_from_doc(registry_doc or bootstrap_get_connection(connection_id) or {})
        if legacy and (
            legacy.get("allowed_databases")
            or legacy.get("allowed_schemas")
            or legacy.get("allowed_tables")
            or legacy.get("allowed_dashboards")
        ):
            write_scope_delta(connection_id, catalog, legacy)
            if registry_doc:
                registry_put_connection(registry_doc)
            return legacy
    return dict(_DEFAULT_SCOPE)


def _get_raw_doc(connection_id: str) -> dict[str, Any] | None:
    return bootstrap_get_connection(connection_id)


def _persist_doc(doc: dict[str, Any], *, write_delta: bool = True) -> dict[str, Any]:
    registry_put_connection(doc)
    if write_delta:
        write_connection_delta(doc)
    datasource = str(doc.get("datasource") or "databricks")
    parsed = _parse_doc(doc, include_scope=True)
    _notify_connection_write(datasource, str(doc.get("id") or "") or None, value=parsed)
    return parsed


def _list_docs(datasource: str | None = None) -> list[dict[str, Any]]:
    if datasource:
        return bootstrap_list_connections(datasource)
    merged: dict[str, dict[str, Any]] = {}
    for ds in ("databricks", "snowflake", "bigquery"):
        for doc in bootstrap_list_connections(ds):
            cid = str(doc.get("id") or "")
            if cid:
                merged[cid] = doc
    return list(merged.values())


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def _normalize_table_scope_value(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parts = [p.strip() for p in raw.split(".") if p.strip()]
    if len(parts) >= 5 and parts[0:2] == parts[2:4]:
        return ".".join([parts[0], parts[1], parts[-1]])
    return ".".join(parts) if parts else raw


def _normalize_scope_values(values: list[Any] | None, *, table: bool = False) -> list[str]:
    if not values:
        return []
    normalized: list[str] = []
    for value in values:
        raw = _normalize_table_scope_value(value) if table else str(value or "").strip()
        if raw:
            normalized.append(raw)
    return _dedupe(normalized)


def _notify_connection_write(
    datasource: str,
    connection_id: str | None,
    *,
    value: dict[str, Any] | None = None,
    deleted: bool = False,
) -> None:
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    event = WriteEvent.CONNECTION_DELETE if deleted else WriteEvent.CONNECTION_SAVE
    on_write(
        event,
        get_metadata_cache_service(),
        datasource=datasource,
        connection_id=connection_id,
        value=value,
    )


def list_connections(datasource: str, *, include_scope: bool = False) -> list[dict[str, Any]]:
    """List connections from local registry. Scope is loaded from Delta only when ``include_scope=True``."""
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache_key = keys.connections_list_cached(datasource, include_scope=include_scope)

    def _load() -> list[dict[str, Any]]:
        conns = [_parse_doc(d, include_scope=include_scope) for d in bootstrap_list_connections(datasource)]
        return sorted(conns, key=lambda x: (x.get("connection_name", ""), x.get("environment", "")))

    return get_metadata_cache_service().get_or_load(cache_key, namespace="connections", loader=_load) or []


def get_connection(datasource: str, connection_id: str) -> dict[str, Any] | None:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache_key = keys.connection(datasource, connection_id)

    def _load() -> dict[str, Any] | None:
        doc = _get_raw_doc(connection_id)
        if not doc or str(doc.get("datasource", "")).lower() != datasource.lower():
            return None
        return _parse_doc(doc, include_scope=True)

    return get_metadata_cache_service().get_or_load(cache_key, namespace="connections", loader=_load)


def create_connection(
    datasource: str,
    *,
    connection_name: str,
    environment: str,
    region: str | None = None,
    description: str | None = None,
    owner_team: str | None = None,
    created_by: str | None = None,
    s3_root: str | None = None,
) -> dict[str, Any]:
    existing_names = {
        str(existing.get("connection_name") or "")
        for existing in list_connections(datasource)
    }
    base_name = connection_name
    if connection_name in existing_names:
        index = 2
        while f"{base_name} ({index})" in existing_names:
            index += 1
        connection_name = f"{base_name} ({index})"
    connection_id = str(uuid.uuid4())
    now = _now()
    catalog_name = catalog_name_for_connection(connection_id)
    from app.services.databricks.storage_validation_service import resolve_s3_root_for_connection

    managed_location = resolve_s3_root_for_connection({"s3_root": s3_root}) if s3_root is not None else None
    conn = {
        "id": connection_id,
        "datasource": datasource,
        "connection_name": connection_name,
        "environment": environment,
        "region": region,
        "description": description,
        "owner_team": owner_team,
        "created_at": now,
        "updated_at": now,
        "last_tested_at": None,
        "test_status": "not_tested",
        "test_error": None,
        "test_latency_ms": None,
        "is_active": False,
        "created_by": created_by,
        "storage_mode": "external" if managed_location else "managed",
        "s3_root": managed_location,
        "catalog_name": catalog_name,
    }
    return _persist_doc(conn)


def provision_connection_with_credentials(
    datasource: str,
    connection_id: str,
    credentials: dict[str, Any],
) -> dict[str, Any] | None:
    doc = _get_raw_doc(connection_id)
    if not doc or datasource != "databricks":
        return _parse_doc(doc) if doc else None

    catalog_name = str(doc.get("catalog_name") or "").strip() or catalog_name_for_connection(connection_id)
    doc["catalog_name"] = catalog_name
    already_provisioned = str(doc.get("catalog_scan_status") or "") == "provisioned"

    if already_provisioned:
        doc["test_error"] = None
        doc["updated_at"] = _now()
        return _persist_doc(doc, write_delta=False)

    try:
        from app.services.databricks.storage_validation_service import resolve_s3_root_for_connection

        managed_location = resolve_s3_root_for_connection(doc)
        result = provision_catalog_with_connection_credentials(
            connection_id=connection_id,
            credentials=credentials,
            s3_root=managed_location,
            catalog_name=catalog_name,
        )
        doc["catalog_name"] = result.catalog
        doc["catalog_scan_status"] = "provisioned"
        doc["storage_mode"] = "external" if managed_location else "managed"
        doc["s3_root"] = managed_location
        doc["test_error"] = None
    except Exception as exc:
        doc["catalog_scan_status"] = "provision_failed"
        doc["test_error"] = str(exc)
        doc["updated_at"] = _now()
        return _persist_doc(doc)

    try:
        from app.providers.databricks.connection_registry import sync_connection_credentials_to_delta

        sync_connection_credentials_to_delta(
            connection_id=connection_id,
            connector=datasource,
            credentials=credentials,
            metadata=doc,
            catalog=doc["catalog_name"],
        )
        doc["catalog_scan_status"] = "provisioned"
        doc["test_error"] = None
    except Exception as sync_exc:
        doc["catalog_scan_status"] = "provision_failed"
        doc["test_error"] = f"Catalog ready but credential sync failed: {sync_exc}"
    doc["updated_at"] = _now()
    # sync_connection_credentials_to_delta already writes control.connections in Delta.
    return _persist_doc(doc, write_delta=False)


def update_connection(
    datasource: str,
    connection_id: str,
    *,
    connection_name: str | None = None,
    environment: str | None = None,
    region: str | None = None,
    description: str | None = None,
    owner_team: str | None = None,
    s3_root: str | None = None,
) -> dict[str, Any] | None:
    doc = _get_raw_doc(connection_id)
    if not doc:
        return None
    from app.services.databricks.storage_validation_service import resolve_s3_root_for_connection

    for key, value in {
        "connection_name": connection_name,
        "environment": environment,
        "region": region,
        "description": description,
        "owner_team": owner_team,
    }.items():
        if value is not None:
            doc[key] = value
    if s3_root is not None:
        resolved = resolve_s3_root_for_connection({"s3_root": s3_root})
        doc["s3_root"] = resolved
        doc["storage_mode"] = "external" if resolved else "managed"
    doc["updated_at"] = _now()
    return _persist_doc(doc)


def delete_connection(datasource: str, connection_id: str) -> bool:
    doc = _get_raw_doc(connection_id)
    catalog = str((doc or {}).get("catalog_name") or "") or catalog_for_connection(connection_id)
    from app.providers.databricks.control_plane_store import delete_row, platform_catalog, sql_client_for_connection

    if (
        catalog
        and catalog != (platform_catalog() or "")
        and str((doc or {}).get("catalog_scan_status") or "") == "provisioned"
    ):
        client = sql_client_for_connection(connection_id)
        if client:
            try:
                delete_row(client, catalog, "control", "connections", "id", connection_id)
            except Exception:
                pass
    bootstrap_ok = bootstrap_delete_connection(connection_id, datasource)
    _notify_connection_write(datasource, connection_id, deleted=True)
    return bootstrap_ok or doc is not None


def update_test_result(
    datasource: str,
    connection_id: str,
    status: str,
    error: str | None = None,
    latency_ms: float | None = None,
) -> None:
    doc = _get_raw_doc(connection_id)
    if not doc:
        return
    doc.update({
        "last_tested_at": _now(),
        "test_status": status,
        "test_error": error,
        "test_latency_ms": latency_ms,
        "updated_at": _now(),
    })
    _persist_doc(doc, write_delta=False)


def save_scope(
    datasource: str,
    connection_id: str,
    *,
    scope_enabled: bool = True,
    allowed_databases: list[str] | None = None,
    allowed_schemas: list[str] | None = None,
    allowed_tables: list[str] | None = None,
    allowed_dashboards: list[str] | None = None,
) -> dict[str, Any] | None:
    doc = _get_raw_doc(connection_id)
    if not doc:
        return None
    current = _resolve_scope(connection_id, datasource, doc)
    scope = {
        "scope_enabled": scope_enabled,
        "allowed_databases": _normalize_scope_values(allowed_databases)
        if allowed_databases is not None
        else current.get("allowed_databases", []),
        "allowed_schemas": _normalize_scope_values(allowed_schemas)
        if allowed_schemas is not None
        else current.get("allowed_schemas", []),
        "allowed_tables": _normalize_scope_values(allowed_tables, table=True)
        if allowed_tables is not None
        else current.get("allowed_tables", []),
        "allowed_dashboards": _normalize_scope_values(allowed_dashboards)
        if allowed_dashboards is not None
        else current.get("allowed_dashboards", []),
    }
    catalog = str(doc.get("catalog_name") or "") or catalog_for_connection(connection_id) or ""
    if not catalog:
        return None
    if not write_scope_delta(connection_id, catalog, scope):
        raise RuntimeError(
            "Failed to save scope to Databricks. Verify the connection DQ catalog is provisioned "
            "(re-run Verify & Provision in Integrations)."
        )
    doc["updated_at"] = _now()
    registry_put_connection(doc)
    write_connection_delta(doc)
    scope_parsed = _scope_from_delta_doc(scope)
    from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

    on_write(
        WriteEvent.SCOPE_SAVE,
        get_metadata_cache_service(),
        connection_id=connection_id,
        value=scope_parsed,
    )
    return scope_parsed


def get_scope(datasource: str, connection_id: str) -> dict[str, Any] | None:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache_key = keys.scope(connection_id)

    def _load() -> dict[str, Any] | None:
        doc = _get_raw_doc(connection_id)
        if not doc or str(doc.get("datasource", "")).lower() != datasource.lower():
            return None
        return _resolve_scope(connection_id, datasource, doc)

    return get_metadata_cache_service().get_or_load(cache_key, namespace="scope", loader=_load)


def set_active_connection(datasource: str, environment: str, connection_id: str | None) -> None:
    target_env = environment
    if connection_id:
        target_doc = _get_raw_doc(connection_id)
        if target_doc and target_doc.get("environment"):
            target_env = str(target_doc["environment"])
    for doc in list_connections(datasource):
        cid = str(doc.get("id") or "")
        raw = _get_raw_doc(cid) or doc
        if connection_id and raw.get("environment") != target_env and cid != connection_id:
            continue
        if not connection_id and raw.get("environment") != environment:
            continue
        desired = cid == connection_id
        if bool(raw.get("is_active")) == desired:
            continue
        raw["is_active"] = desired
        raw["updated_at"] = _now()
        _persist_doc(raw)


def deactivate_connection_by_id(datasource: str, connection_id: str) -> dict[str, Any] | None:
    raw = _get_raw_doc(connection_id)
    if not raw or str(raw.get("datasource") or "").lower() != datasource.lower():
        return None
    if raw.get("is_active"):
        raw["is_active"] = False
        raw["updated_at"] = _now()
        return _persist_doc(raw)
    return _parse_doc(raw)


def update_inventory_count(datasource: str, connection_id: str, count: int) -> None:
    update_catalog_metadata(datasource, connection_id, table_count=count)


def update_catalog_metadata(
    datasource: str,
    connection_id: str,
    *,
    table_count: int | None = None,
    last_discovered_at: str | None = None,
    scan_status: str | None = None,
) -> None:
    doc = _get_raw_doc(connection_id)
    if not doc:
        return
    doc["updated_at"] = _now()
    if table_count is not None:
        doc["inventory_table_count"] = table_count
        doc["catalog_table_count"] = table_count
    if last_discovered_at is not None:
        doc["catalog_last_discovered_at"] = last_discovered_at
    if scan_status is not None:
        doc["catalog_scan_status"] = scan_status
    _persist_doc(doc, write_delta=False)


def get_active_connection_id(datasource: str, environment: str) -> str | None:
    fallback_id: str | None = None
    for conn in list_connections(datasource):
        if conn.get("is_active"):
            cid = str(conn.get("id") or "") or None
            if conn.get("environment") == environment:
                return cid
            if fallback_id is None:
                fallback_id = cid
    return fallback_id
