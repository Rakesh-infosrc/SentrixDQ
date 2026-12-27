"""Auto-provision the implicit workspace-native Databricks connection."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.control_plane_store import bootstrap_get_connection, registry_put_connection
from app.providers.databricks.legacy.connections_store import _parse_doc
from app.providers.databricks.provisioner import catalog_name_for_connection
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    default_control_catalog,
    is_workspace_identity_active,
    list_unity_catalogs,
    workspace_host,
)

logger = logging.getLogger(__name__)

_WORKSPACE_NATIVE_DISMISSED_KEY = "__workspace_native_deleted__"
_WORKSPACE_NATIVE_DISMISSED: bool | None = None
_WORKSPACE_ENSURED_DOC: dict[str, Any] | None = None


def _is_workspace_connection_dismissed() -> bool:
    global _WORKSPACE_NATIVE_DISMISSED
    if _WORKSPACE_NATIVE_DISMISSED is not None:
        return _WORKSPACE_NATIVE_DISMISSED
    try:
        from app.providers.databricks.control_plane_store import platform_catalog, read_scope_delta

        catalog = platform_catalog()
        if catalog:
            marker = read_scope_delta(_WORKSPACE_NATIVE_DISMISSED_KEY, catalog)
            if isinstance(marker, dict) and marker.get("scope_enabled") is True:
                _WORKSPACE_NATIVE_DISMISSED = True
                return True
    except Exception:
        pass
    _WORKSPACE_NATIVE_DISMISSED = False
    return False


def mark_workspace_connection_deleted(deleted: bool = True) -> None:
    global _WORKSPACE_NATIVE_DISMISSED, _WORKSPACE_ENSURED_DOC
    _WORKSPACE_NATIVE_DISMISSED = deleted
    if deleted:
        _WORKSPACE_ENSURED_DOC = None
    try:
        from app.providers.databricks.control_plane_store import platform_catalog, write_scope_delta

        catalog = platform_catalog()
        if catalog:
            write_scope_delta(
                _WORKSPACE_NATIVE_DISMISSED_KEY,
                catalog,
                {
                    "scope_enabled": deleted,
                    "allowed_databases": [],
                    "allowed_schemas": [],
                    "allowed_tables": [],
                    "allowed_dashboards": [],
                },
            )
    except Exception as exc:
        logger.debug("[workspace-identity] dismissed marker update skipped: %s", exc)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_catalog_name() -> str:
    settings = get_databricks_settings()
    configured = (settings.default_catalog or "").strip()
    if configured:
        return configured
    detected = default_control_catalog()
    if detected:
        return detected
    return catalog_name_for_connection(WORKSPACE_CONNECTION_ID)


def ensure_workspace_connection(*, datasource: str = "databricks", force: bool = False) -> dict[str, Any] | None:
    """Ensure the implicit workspace connection exists when native identity is active."""
    global _WORKSPACE_ENSURED_DOC
    if not is_workspace_identity_active() or datasource != "databricks":
        return None
    if force:
        mark_workspace_connection_deleted(False)
    elif _is_workspace_connection_dismissed():
        return None
    elif _WORKSPACE_ENSURED_DOC is not None:
        return dict(_WORKSPACE_ENSURED_DOC)

    existing = bootstrap_get_connection(WORKSPACE_CONNECTION_ID)
    host = workspace_host()
    catalog_name = _resolve_catalog_name()

    if existing:
        updated = dict(existing)
        changed = False
        if updated.get("test_status") != "connected":
            updated["test_status"] = "connected"
            changed = True
        if not updated.get("is_active", True):
            updated["is_active"] = True
            changed = True
        if catalog_name and updated.get("catalog_name") != catalog_name:
            updated["catalog_name"] = catalog_name
            changed = True
        if host and not updated.get("host"):
            updated["host"] = host
            changed = True
        if changed:
            updated["updated_at"] = _now()
            updated["last_tested_at"] = _now()
            registry_put_connection(updated)
        parsed = _parse_doc(updated, include_scope=False)
        _WORKSPACE_ENSURED_DOC = parsed
        return dict(parsed)

    now = _now()
    doc: dict[str, Any] = {
        "id": WORKSPACE_CONNECTION_ID,
        "datasource": datasource,
        "connection_name": "Databricks Workspace",
        "environment": "PROD",
        "region": None,
        "description": "Auto-bound workspace connection (Databricks App identity).",
        "owner_team": "platform",
        "created_at": now,
        "updated_at": now,
        "last_tested_at": now,
        "test_status": "connected",
        "test_error": None,
        "test_latency_ms": None,
        "is_active": True,
        "inventory_table_count": 0,
        "catalog_table_count": 0,
        "catalog_last_discovered_at": None,
        "catalog_scan_status": "idle",
        "created_by": "workspace-identity",
        "storage_mode": "external",
        "s3_root": None,
        "catalog_name": catalog_name,
        "host": host,
        "auth_mode": "workspace_identity",
    }
    registry_put_connection(doc)
    logger.info("[workspace-identity] created workspace-native connection catalog=%s", catalog_name)
    parsed = _parse_doc(doc, include_scope=False)
    _WORKSPACE_ENSURED_DOC = parsed
    return dict(parsed)


def workspace_context_payload() -> dict[str, Any]:
    catalogs = list_unity_catalogs()
    conn = ensure_workspace_connection(force=True)
    return {
        "native": is_workspace_identity_active(),
        "connection_id": WORKSPACE_CONNECTION_ID,
        "workspace_host": workspace_host(),
        "warehouse_http_path": (get_databricks_settings().http_path or None),
        "unity_catalogs": catalogs,
        "default_catalog": conn.get("catalog_name") if conn else None,
        "connection": conn,
    }
