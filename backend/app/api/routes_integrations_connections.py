"""
Enterprise connections API: multiple connections per datasource, test gate, scope, visible-tables.
"""
from __future__ import annotations

import json
import threading
import time

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from app.services.platform.store_factory import get_secret_store, get_connections_store
from app.services.integrations.registry import get_connector, is_integration_datasource
from app.services.integrations.bi_tools import (
    fetch_bi_dashboards,
    is_bi_datasource,
    normalize_bi_credentials,
    run_bi_connection_test,
)
from app.core.dependencies import get_current_user, require_super_admin
from app.domain.auth_models import User, UserRole
from app.services.rbac_scope_service import RbacScopeService
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    is_workspace_identity_active,
)
from app.services.databricks.workspace_connection_service import ensure_workspace_connection
import logging

logger = logging.getLogger(__name__)

_NATIVE_ONBOARDING_MSG = (
    "Manual Databricks onboarding is disabled in workspace-native mode. "
    "Open the installed App to use your workspace identity."
)


def _guard_manual_databricks_onboarding(
    datasource: str,
    connection_id: str | None = None,
) -> None:
    """Allow full management of both manual and workspace-native Databricks connections."""
    return None


def _require_connection_access(
    datasource: str,
    connection_id: str,
    user: User,
) -> dict[str, Any]:
    """Allow Super Admins, owners, or authorized workspace users to manage Databricks connections."""
    conn = get_connections_store().get_connection(datasource, connection_id)

    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")

    if datasource == "databricks":
        if user.role == UserRole.SUPER_ADMIN:
            return conn

        if str(conn.get("created_by") or "").casefold() == user.username.casefold():
            return conn

        if connection_id == WORKSPACE_CONNECTION_ID and is_workspace_identity_active():
            cname = (conn.get("connection_name") or "").strip() or None
            if RbacScopeService.connection_allowed(user, datasource, connection_id, cname):
                return conn

        raise HTTPException(
            status_code=403,
            detail="You can only manage Databricks connections that you created.",
        )

    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Operation not permitted. Super Admin access required.",
        )

    return conn

# Discovery uses Metadata Serving Layer (see _discover_tables)
_DISCOVERY_LIST_LOCK = threading.Lock()
_DISCOVERY_LIST_CACHE: dict[tuple[str, str, str], tuple[float, Any]] = {}
_DISCOVERY_LIST_TTL_SEC = 60.0


def _get_cached_discovery_list(kind: str, datasource: str, connection_id: str, extra: str = "") -> Any | None:
    key = (kind, f"{datasource.lower()}:{connection_id}", extra)
    with _DISCOVERY_LIST_LOCK:
        item = _DISCOVERY_LIST_CACHE.get(key)
        if item and (time.monotonic() - item[0]) < _DISCOVERY_LIST_TTL_SEC:
            return item[1]
    return None


def _set_cached_discovery_list(kind: str, datasource: str, connection_id: str, value: Any, extra: str = "") -> None:
    key = (kind, f"{datasource.lower()}:{connection_id}", extra)
    with _DISCOVERY_LIST_LOCK:
        _DISCOVERY_LIST_CACHE[key] = (time.monotonic(), value)


def _clear_cached_discovery_list(datasource: str, connection_id: str) -> None:
    prefix = f"{datasource.lower()}:{connection_id}"
    with _DISCOVERY_LIST_LOCK:
        for k in [k for k in _DISCOVERY_LIST_CACHE if k[1] == prefix]:
            _DISCOVERY_LIST_CACHE.pop(k, None)


def _discovery_user_scope(connection_id: str, user: User) -> str:
    if connection_id == WORKSPACE_CONNECTION_ID and is_workspace_identity_active():
        return user.username.casefold()
    return ""

router = APIRouter(prefix="/integrations", tags=["integrations-connections"])


# --- Request/response models ---

class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_name: str = Field(..., min_length=1)
    environment: str = Field(..., pattern="^(DEV|QA|PROD)$")
    region: str | None = None
    description: str | None = None
    owner_team: str | None = None
    s3_root: str | None = None


class ConnectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_name: str | None = Field(None, min_length=1)
    environment: str | None = Field(None, pattern="^(DEV|QA|PROD)$")
    region: str | None = None
    description: str | None = None
    owner_team: str | None = None
    s3_root: str | None = None


class CredentialsPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    payload: dict[str, Any] = Field(default_factory=dict)


class ScopePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_enabled: bool = True
    allowed_databases: list[str] = Field(default_factory=list)
    allowed_schemas: list[str] = Field(default_factory=list)
    allowed_tables: list[str] = Field(default_factory=list)
    allowed_dashboards: list[str] = Field(default_factory=list)


class LookerStudioOAuthStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None



def _merge_credential_payload(
    datasource: str,
    connection_id: str,
    incoming: dict[str, Any],
) -> dict[str, Any]:
    """Merge incoming credential fields with existing secret (preserve masked / omitted secrets)."""
    existing = get_secret_store().load_secret(datasource, connection_id) or {}
    merged = dict(existing)
    for key, val in (incoming or {}).items():
        if val is None:
            continue
        if isinstance(val, str):
            stripped = val.strip()
            if not stripped or stripped == "••••••••":
                continue
        merged[key] = val
    return merged


def _log_connection_audit(admin: User, action: str, connection_id: str, details: dict[str, Any]) -> None:
    try:
        from app.core.config import get_settings
        from app.core.databricks_config import get_databricks_settings

        if (get_settings().platform or "").lower() == "databricks" and not get_databricks_settings().host:
            return
        from app.services.audit_service import audit_service

        audit_service.log_config_change(
            user=admin,
            action=action,
            resource_type="CONNECTION",
            resource_id=connection_id,
            details=details,
        )
    except Exception as exc:
        logger.warning("Connection audit log skipped: %s", exc)


def _get_creds(datasource: str, connection_id: str) -> dict[str, Any]:
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        raise HTTPException(
            status_code=400,
            detail="No credentials saved for this connection. Save credentials in Step 1 first.",
        )
    return creds


def _test_connection(datasource: str, connection_id: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    c = get_connector(datasource)
    if not c:
        raise HTTPException(status_code=404, detail=f"Unsupported datasource '{datasource}'.")
    if datasource == "gcp":
        try:
            import google.auth
            _, project = google.auth.default()
            return {"status": "success", "message": "GCP ADC identity validated.", "latency_ms": None, "project_id": project}
        except Exception as e:
             return {"status": "failed", "message": str(e), "latency_ms": None}
    if not payload:
        payload = _get_creds(datasource, connection_id)
    normalized = c.normalize(payload)
    start = time.perf_counter()
    result = c.test(normalized)
    latency_ms = (time.perf_counter() - start) * 1000
    return {
        "status": result.status,
        "message": result.message,
        "latency_ms": round(latency_ms, 2),
        "last_tested_ts": result.last_tested_ts,
    }


def _discover_tables_uncached(
    datasource: str, creds: dict[str, Any], schema: str | None, database: str | None = None
) -> dict[str, Any]:
    logger.info(f"Starting discovery for {datasource} (schema={schema}, database={database})")
    try:
        res = {"tables": [], "count": 0}
        if datasource == "databricks":
            from app.api.routes_rules import _discover_databricks_tables

            res = _discover_databricks_tables(creds, schema, allowed_databases=[database] if database else None)
            logger.info(f"Databricks discovery returned {res.get('count', 0)} tables for catalog={database}")
        elif datasource == "snowflake":
            from app.api.routes_rules import _discover_snowflake_tables

            res = _discover_snowflake_tables(creds, schema, database_name=database)
            logger.info(f"Snowflake discovery returned {res.get('count', 0)} tables")
        elif datasource == "bigquery":
            from app.api.routes_rules import _discover_bigquery_tables

            res = _discover_bigquery_tables(creds, schema, project_id=database)
            logger.info(f"BigQuery discovery returned {res.get('count', 0)} tables")
        elif datasource == "clickhouse":
            from app.services.integrations.lakehouse_connectors import discover_clickhouse_tables

            res = discover_clickhouse_tables(creds, schema or database)
        elif datasource == "aws_athena":
            from app.services.integrations.lakehouse_connectors import discover_athena_tables

            res = discover_athena_tables(creds, schema or database)
        elif datasource == "postgresql":
            from app.services.integrations.lakehouse_connectors import discover_postgresql_tables

            res = discover_postgresql_tables(creds, schema)
        return res
    except Exception as e:
        logger.error(f"Discovery helper failed: {e}", exc_info=True)
    return {"tables": [], "count": 0}


def _discover_tables(
    datasource: str,
    creds: dict[str, Any],
    schema: str | None,
    database: str | None = None,
    cache_key: str | None = None,
) -> dict[str, Any]:
    if cache_key:
        from app.services.cache.metadata import get_metadata_cache_service, keys

        full_key = keys.discovery(cache_key, database or "", schema or "")
        result = get_metadata_cache_service().get_or_load(
            full_key,
            namespace="discovery",
            loader=lambda: _discover_tables_uncached(datasource, creds, schema, database),
        )
        if result is not None:
            logger.info("Using metadata cache for discovery %s", full_key)
            return result
    return _discover_tables_uncached(datasource, creds, schema, database)



@router.get("/{datasource}/connections")
def list_connections(datasource: str, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    """List connections for a datasource, filtered by role and assigned connection scope."""
    if not is_integration_datasource(datasource):
        raise HTTPException(status_code=404, detail=f"Unsupported datasource '{datasource}'.")
    
    if datasource == "databricks" and is_workspace_identity_active():
        ensure_workspace_connection(datasource=datasource)

    conns = get_connections_store().list_connections(datasource)
    logger.info("LIST_CONNS: datasource=%s raw_count=%s user=%s role=%s", datasource, len(conns), current_user.username, current_user.role)

    filtered: list[dict[str, Any]] = []
    for c in conns:
        cid = c.get("id")
        conn_name = (c.get("connection_name") or "").strip() or None
        # Visibility is RBAC-only: explicit connection scope, team/app-inherited scope,
        # or table tokens that infer connection ids (see RbacScopeService.get_effective_scopes).
        is_owner = (
            datasource == "databricks"
            and cid != WORKSPACE_CONNECTION_ID
            and str(c.get("created_by") or "").casefold() == current_user.username.casefold()
        )
        if RbacScopeService.is_super_admin(current_user) or is_owner or RbacScopeService.connection_allowed(
            current_user, datasource, cid, conn_name
        ):
            filtered.append(c)

    return {"datasource": datasource, "connections": filtered}




@router.post("/{datasource}/connections")
def create_connection(
    datasource: str, 
    body: ConnectionCreate,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Create a new connection (metadata only). Credentials are saved separately."""
    logging.info(f"Creating connection: {datasource}")
    if not is_integration_datasource(datasource):
        raise HTTPException(status_code=404, detail=f"Unsupported datasource '{datasource}'.")
    if datasource != "databricks" and current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Operation not permitted. Super Admin access required.",
        )
    try:
        create_kwargs = {
            "connection_name": body.connection_name,
            "environment": body.environment,
            "region": body.region,
            "description": body.description,
            "owner_team": body.owner_team,
            "created_by": current_user.username,
        }
        if body.s3_root:
            from app.services.databricks.storage_validation_service import resolve_s3_root_for_connection

            resolved = resolve_s3_root_for_connection({"s3_root": body.s3_root})
            if resolved:
                create_kwargs["s3_root"] = resolved
        try:
            conn = get_connections_store().create_connection(datasource, **create_kwargs)
        except TypeError:
            create_kwargs.pop("s3_root", None)
            conn = get_connections_store().create_connection(datasource, **create_kwargs)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
        
    _log_connection_audit(
        current_user,
        "CREATE_CONNECTION",
        conn.get("id") or "unknown",
        {"name": body.connection_name, "datasource": datasource},
    )
    
    return conn


@router.get("/{datasource}/connections/{connection_id}")
def get_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Get a connection's metadata and scope. Credentials are never returned."""
    conn = _require_connection_access(datasource, connection_id, current_user)

    _log_connection_audit(
        current_user,
        "ACTIVATE_CONNECTION",
        connection_id,
        {"datasource": datasource},
    )
    return conn


@router.put("/{datasource}/connections/{connection_id}")
def update_connection(
    datasource: str,
    connection_id: str,
    body: ConnectionUpdate,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Update connection metadata."""
    _require_connection_access(datasource, connection_id, current_user)

    conn = get_connections_store().update_connection(
        datasource,
        connection_id,
        connection_name=body.connection_name,
        environment=body.environment,
        region=body.region,
        description=body.description,
        owner_team=body.owner_team,
        s3_root=body.s3_root,
    )
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")

    _log_connection_audit(
        current_user,
        "UPDATE_CONNECTION",
        connection_id,
        {"name": body.connection_name, "datasource": datasource},
    )
    return conn


@router.delete("/{datasource}/connections/{connection_id}")
def delete_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete a connection. Does not remove saved credentials."""
    is_workspace_native_conn = (
        datasource == "databricks"
        and connection_id == WORKSPACE_CONNECTION_ID
        and is_workspace_identity_active()
    )
    if is_workspace_native_conn:
        conn = get_connections_store().get_connection(datasource, connection_id)
        if not conn:
            raise HTTPException(status_code=404, detail="Connection not found.")
        cname = (conn.get("connection_name") or "").strip() or None
        if not (
            RbacScopeService.is_super_admin(current_user)
            or RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname)
        ):
            raise HTTPException(status_code=403, detail="Access denied for this connection.")
    else:
        _require_connection_access(datasource, connection_id, current_user)

    ok = get_connections_store().delete_connection(datasource, connection_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Connection not found.")
    _clear_cached_discovery_list(datasource, connection_id)

    if is_workspace_native_conn:
        from app.services.databricks.workspace_connection_service import mark_workspace_connection_deleted

        mark_workspace_connection_deleted(True)

    _log_connection_audit(
        current_user,
        "DELETE_CONNECTION",
        connection_id,
        {"datasource": datasource},
    )
    return {"status": "deleted", "connection_id": connection_id}


@router.post("/{datasource}/connections/{connection_id}/credentials")
def save_connection_credentials(
    datasource: str,
    connection_id: str,
    body: CredentialsPayload,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Save credentials for this connection."""
    _require_connection_access(datasource, connection_id, current_user)
    merged = _merge_credential_payload(datasource, connection_id, body.payload or {})
    if is_bi_datasource(datasource):
        normalized = normalize_bi_credentials(datasource, merged)
    else:
        c = get_connector(datasource)
        if not c:
            raise HTTPException(status_code=404, detail=f"Unsupported datasource '{datasource}'.")
        normalized = c.normalize(merged)
    get_secret_store().save_secret(datasource, normalized, connection_id=connection_id)
    _clear_cached_discovery_list(datasource, connection_id)

    _log_connection_audit(current_user, "SAVE_CREDENTIALS", connection_id, {"datasource": datasource})
    return {"status": "success", "message": "Credentials saved (masked)."}


CONNECTION_TEST_TIMEOUT_SEC = 45
CONNECTION_PROVISION_TIMEOUT_SEC = 120


def _provision_databricks_connection(
    datasource: str,
    connection_id: str,
    payload: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    provision = getattr(get_connections_store(), "provision_connection_with_credentials", None)
    if not callable(provision):
        return result

    provision_payload = payload
    if connection_id == WORKSPACE_CONNECTION_ID and is_workspace_identity_active():
        from app.services.databricks.workspace_identity import resolve_sql_credentials

        provision_payload = {**dict(payload), **resolve_sql_credentials(prefer_user=False)}

    conn_doc = get_connections_store().get_connection(datasource, connection_id) or {}
    stages: list[dict[str, Any]] = list(result.get("stages") or [])

    from app.services.databricks.storage_validation_service import (
        confirm_provisioned_catalog_storage,
        resolve_s3_root_for_connection,
        validate_databricks_storage,
    )

    s3_root = resolve_s3_root_for_connection(conn_doc)
    if s3_root:
        validation = validate_databricks_storage(
            provision_payload,
            s3_root,
            connection_id=connection_id,
        )
        stages = [s for s in stages if s.get("id") not in {st["id"] for st in validation.get("stages", [])}]
        stages.extend(validation.get("stages") or [])
        result["stages"] = stages
        result["s3_root"] = validation.get("s3_root") or s3_root
        result["storage_mode"] = "external"
        if not validation.get("ok"):
            result["status"] = "failed"
            result["message"] = str(validation.get("message") or "Custom S3 storage validation failed.")
            result["provisioning_status"] = "failed"
            result["provisioning_message"] = result["message"]
            result["remediation"] = validation.get("remediation")
            get_connections_store().update_test_result(
                datasource,
                connection_id,
                status="failed",
                error=result["message"],
            )
            return result
    else:
        if not any(s.get("id") == "s3_format" for s in stages):
            stages.append(
                {
                    "id": "s3_format",
                    "label": "Custom S3 storage",
                    "status": "skipped",
                    "detail": "No S3 path on connection — using Databricks workspace default storage",
                }
            )
        result["stages"] = stages
        result["storage_mode"] = "managed"

    conn_doc = provision(datasource, connection_id, provision_payload)
    if not conn_doc:
        stages.append(
            {
                "id": "provision",
                "label": "DQ backend provisioning",
                "status": "failed",
                "detail": "Provisioner returned no connection document",
            }
        )
        result["stages"] = stages
        return result

    catalog_name = conn_doc.get("catalog_name")
    scan_status = conn_doc.get("catalog_scan_status")
    if catalog_name:
        result["catalog_name"] = catalog_name
    if scan_status == "provisioned":
        stages.append(
            {
                "id": "provision",
                "label": "DQ backend provisioning",
                "status": "passed",
                "detail": f"Catalog {catalog_name}",
            }
        )
        result["stages"] = stages
        result["provisioning_status"] = "ready"
        loc_detail = f" Storage: {s3_root}." if s3_root else " Using Databricks workspace default storage."
        result["provisioning_message"] = (
            f"Backend configuration is ready. Unity Catalog `{catalog_name}` "
            "was created with DQ control, config, results, and snapshot schemas."
            f"{loc_detail}"
        )
        result["storage_mode"] = "external" if s3_root else "managed"
        if s3_root and catalog_name:
            confirm = confirm_provisioned_catalog_storage(
                provision_payload,
                catalog_name=str(catalog_name),
                expected_s3_root=s3_root,
            )
            stages = [s for s in stages if s.get("id") != "storage_confirm"]
            stages.extend(confirm.get("stages") or [])
            result["stages"] = stages
            result["catalog_storage_root"] = confirm.get("catalog_storage_root")
            result["sample_table_location"] = confirm.get("sample_table_location")
            if not confirm.get("ok"):
                result["provisioning_status"] = "failed"
                result["provisioning_message"] = str(
                    confirm.get("message") or "Catalog is not on the configured S3 path."
                )
                result["status"] = "failed"
                result["message"] = result["provisioning_message"]
    elif scan_status == "provision_failed":
        err = str(conn_doc.get("test_error") or "unknown error")
        stages.append(
            {
                "id": "provision",
                "label": "DQ backend provisioning",
                "status": "failed",
                "detail": err[:500],
            }
        )
        result["stages"] = stages
        result["provisioning_status"] = "failed"
        result["provisioning_message"] = (
            "Connection succeeded, but backend catalog setup failed: " + err
        )
        from app.services.databricks.storage_validation_service import classify_storage_error

        result["remediation"] = classify_storage_error(err)
    else:
        stages.append(
            {
                "id": "provision",
                "label": "DQ backend provisioning",
                "status": "skipped",
                "detail": "Not completed",
            }
        )
        result["stages"] = stages
        result["provisioning_status"] = "skipped"
        result["provisioning_message"] = "Connection verified; catalog provisioning was not completed."
    return result


@router.post("/{datasource}/connections/{connection_id}/test")
async def test_connection(
    datasource: str,
    connection_id: str,
    body: CredentialsPayload | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Test the connection. On success, Step 3 (Scope) is unlocked."""
    import asyncio

    if datasource == "databricks" and connection_id == WORKSPACE_CONNECTION_ID and is_workspace_identity_active():
        conn = get_connections_store().get_connection(datasource, connection_id)
        if conn is None:
            raise HTTPException(status_code=404, detail="Connection not found.")
        cname = (conn.get("connection_name") or "").strip() or None
        if not (RbacScopeService.is_super_admin(current_user) or RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname)):
            raise HTTPException(status_code=403, detail="Access denied for this connection.")
    else:
        _require_connection_access(datasource, connection_id, current_user)
    raw_body_payload = (body.payload if body else None) or None
    if raw_body_payload:
        payload = _merge_credential_payload(datasource, connection_id, raw_body_payload)
    else:
        payload = None
    if not payload and is_workspace_identity_active() and datasource == "databricks" and connection_id == WORKSPACE_CONNECTION_ID:
        payload = get_secret_store().load_secret(datasource, connection_id)
    if not payload:
        payload = get_secret_store().load_secret(datasource, connection_id)
    if not payload:
        raise HTTPException(status_code=400, detail="No credentials. Save credentials in Step 1 first.")
    try:
        if is_bi_datasource(datasource):
            result = await asyncio.wait_for(
                run_bi_connection_test(datasource, payload or {}),
                timeout=CONNECTION_TEST_TIMEOUT_SEC,
            )
        else:
            result = await asyncio.wait_for(
                asyncio.to_thread(_test_connection, datasource, connection_id, payload),
                timeout=CONNECTION_TEST_TIMEOUT_SEC,
            )
    except asyncio.TimeoutError:
        result = {
            "status": "failed",
            "message": (
                f"Connection test timed out after {CONNECTION_TEST_TIMEOUT_SEC} seconds. "
                "Verify host, token, warehouse status, and network."
            ),
            "latency_ms": None,
        }
    if (
        result.get("status") == "success"
        and raw_body_payload
        and not (datasource == "databricks" and connection_id == WORKSPACE_CONNECTION_ID)
    ):
        if is_bi_datasource(datasource):
            normalized_creds = normalize_bi_credentials(datasource, payload)
        else:
            c = get_connector(datasource)
            normalized_creds = c.normalize(payload) if c else dict(payload)
        get_secret_store().save_secret(datasource, normalized_creds, connection_id=connection_id)
        _clear_cached_discovery_list(datasource, connection_id)
    if datasource != "databricks":
        get_connections_store().update_test_result(
            datasource,
            connection_id,
            status="connected" if result["status"] == "success" else "failed",
            latency_ms=result.get("latency_ms"),
            error=None if result["status"] == "success" else result.get("message"),
        )
    if datasource == "databricks":
        stages: list[dict[str, Any]] = []
        if result["status"] == "success":
            stages.append(
                {
                    "id": "credentials",
                    "label": "SQL warehouse connection",
                    "status": "passed",
                    "detail": f"{result.get('latency_ms')} ms" if result.get("latency_ms") else None,
                }
            )
        elif result.get("latency_ms") is not None or result.get("message"):
            stages.append(
                {
                    "id": "credentials",
                    "label": "SQL warehouse connection",
                    "status": "failed",
                    "detail": str(result.get("message") or ""),
                }
            )
        result["stages"] = stages

    if datasource == "databricks" and result["status"] == "success":
        conn_doc = get_connections_store().get_connection(datasource, connection_id) or {}
        if str(conn_doc.get("catalog_scan_status") or "") == "provisioned":
            catalog_name = conn_doc.get("catalog_name")
            if catalog_name:
                result["catalog_name"] = catalog_name
            result["provisioning_status"] = "ready"
            s3_root = conn_doc.get("s3_root")
            loc_suffix = (
                f" Storage: {s3_root}."
                if s3_root
                else " Using Databricks workspace default storage."
            )
            result["provisioning_message"] = (
                f"Backend configuration is ready. Unity Catalog `{catalog_name}` "
                "was created with DQ control, config, results, and snapshot schemas."
                f"{loc_suffix}"
            )
            result["stages"] = list(result.get("stages") or []) + [
                {
                    "id": "provision",
                    "label": "DQ backend provisioning",
                    "status": "passed",
                    "detail": f"Catalog {catalog_name}",
                }
            ]
            from app.services.databricks.storage_validation_service import (
                confirm_provisioned_catalog_storage,
                resolve_s3_root_for_connection,
            )

            s3_root_resolved = resolve_s3_root_for_connection(conn_doc)
            if s3_root_resolved and catalog_name:
                confirm = confirm_provisioned_catalog_storage(
                    payload,
                    catalog_name=str(catalog_name),
                    expected_s3_root=s3_root_resolved,
                )
                result["stages"] = list(result.get("stages") or []) + list(
                    confirm.get("stages") or []
                )
                result["catalog_storage_root"] = confirm.get("catalog_storage_root")
                result["sample_table_location"] = confirm.get("sample_table_location")
                if not confirm.get("ok"):
                    result["provisioning_status"] = "failed"
                    result["status"] = "failed"
                    result["message"] = str(
                        confirm.get("message") or "Catalog is not on the configured S3 path."
                    )
                    result["provisioning_message"] = result["message"]
        else:
            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(
                        _provision_databricks_connection,
                        datasource,
                        connection_id,
                        payload,
                        result,
                    ),
                    timeout=CONNECTION_PROVISION_TIMEOUT_SEC,
                )
            except asyncio.TimeoutError:
                result["provisioning_status"] = "failed"
                result["provisioning_message"] = (
                    f"Catalog provisioning timed out after {CONNECTION_PROVISION_TIMEOUT_SEC} seconds. "
                    "Credentials are saved locally — retry Verify & provision backend."
                )
                result["stages"] = list(result.get("stages") or []) + [
                    {
                        "id": "provision",
                        "label": "DQ backend provisioning",
                        "status": "failed",
                        "detail": "Timed out",
                    }
                ]

    if datasource == "databricks":
        test_failed = (
            result.get("status") != "success"
            or result.get("provisioning_status") == "failed"
        )
        get_connections_store().update_test_result(
            datasource,
            connection_id,
            status="failed" if test_failed else "connected",
            latency_ms=result.get("latency_ms"),
            error=(
                (result.get("message") or result.get("provisioning_message"))
                if test_failed
                else None
            ),
        )

    _log_connection_audit(
        current_user,
        "TEST_CONNECTION",
        connection_id,
        {"datasource": datasource, "status": result["status"]},
    )
    return result


@router.get("/{datasource}/connections/{connection_id}/databases")
def list_databases(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List databases/catalogs for allowlist selection. Requires a successful test first."""
    _require_connection_access(datasource, connection_id, current_user)
    user_scope = _discovery_user_scope(connection_id, current_user)
    cached_dbs = _get_cached_discovery_list("databases", datasource, connection_id, user_scope)
    if cached_dbs is not None:
        return {"datasource": datasource, "connection_id": connection_id, "databases": cached_dbs}
    creds = _get_creds(datasource, connection_id)
    
    # For Databricks, use Unity Catalog API to list catalogs (never full table discovery).
    if datasource.lower() == "databricks":
        try:
            from app.services.databricks_api import _normalize_hostname
            import requests

            host = creds.get("host") or creds.get("server_hostname")
            token = creds.get("token") or creds.get("access_token")
            if not host or not token:
                return {"datasource": datasource, "connection_id": connection_id, "databases": []}

            base_url = _normalize_hostname(host)
            headers = {"Authorization": f"Bearer {token}"}

            for api_path in ("/api/2.1/unity-catalog/catalogs", "/api/2.0/unity-catalog/catalogs"):
                try:
                    raw_catalogs: list[str] = []
                    params: dict[str, Any] = {}
                    ok = False
                    while True:
                        resp = requests.get(f"{base_url}{api_path}", headers=headers, params=params, timeout=20)
                        if resp.status_code != 200:
                            ok = False
                            logger.warning(
                                "Databricks catalogs API %s failed (HTTP %s)",
                                api_path,
                                resp.status_code,
                            )
                            break
                        ok = True
                        data = resp.json()
                        for c in data.get("catalogs", []):
                            if isinstance(c, dict) and c.get("name"):
                                raw_catalogs.append(str(c["name"]))
                        next_token = data.get("next_page_token")
                        if not next_token:
                            break
                        params = {"page_token": next_token}
                    if ok:
                        catalogs = sorted(set(raw_catalogs))
                        _set_cached_discovery_list("databases", datasource, connection_id, catalogs, user_scope)
                        return {
                            "datasource": datasource,
                            "connection_id": connection_id,
                            "databases": catalogs,
                        }
                except Exception as exc:
                    logger.warning("Databricks catalogs API %s error: %s", api_path, exc)

            # Fast SQL fallback — single warehouse query, not workspace table scan.
            try:
                from app.services.integrations.databricks import normalize_databricks_payload

                p = normalize_databricks_payload(creds)
                from databricks import sql  # type: ignore

                with sql.connect(
                    server_hostname=p["server_hostname"],
                    http_path=p.get("http_path") or "",
                    access_token=p["access_token"],
                ) as conn:
                    with conn.cursor() as cur:
                        cur.execute("SHOW CATALOGS")
                        rows = cur.fetchall()
                        columns = [col[0] for col in (cur.description or [])]
                name_idx = columns.index("catalog") if "catalog" in columns else 0
                catalogs = sorted(
                    str(row[name_idx])
                    for row in rows
                    if row and row[name_idx]
                )
                _set_cached_discovery_list("databases", datasource, connection_id, catalogs, user_scope)
                return {
                    "datasource": datasource,
                    "connection_id": connection_id,
                    "databases": catalogs,
                }
            except Exception as exc:
                logger.error("Databricks SHOW CATALOGS fallback failed: %s", exc)
                return {"datasource": datasource, "connection_id": connection_id, "databases": []}
        except Exception as e:
            logger.error(f"Failed to list Databricks catalogs: {e}")
            return {"datasource": datasource, "connection_id": connection_id, "databases": []}

    # For Snowflake, query databases directly using SHOW DATABASES
    if datasource.lower() == "snowflake":
        try:
            from app.services.integrations.snowflake import normalize_snowflake_payload
            from sqlalchemy import create_engine, text
            from urllib.parse import quote_plus
            
            p = normalize_snowflake_payload(creds)
            account = p.get("account", "")
            user = quote_plus(p.get("user", ""))
            password = quote_plus(p.get("password", ""))
            warehouse = quote_plus(p.get("warehouse", "")) if p.get("warehouse") else ""
            role = quote_plus(p.get("role", "")) if p.get("role") else ""
            
            conn_str_parts = [f"snowflake://{user}:{password}@{account}"]
            if warehouse:
                conn_str_parts.append(f"?warehouse={warehouse}")
            if role:
                conn_str_parts.append(f"&role={role}" if "?" in conn_str_parts[-1] else f"?role={role}")
            
            conn_str = "".join(conn_str_parts)
            engine = create_engine(conn_str)
            
            dbs: set[str] = set()
            with engine.connect() as conn:
                result = conn.execute(text("SHOW DATABASES"))
                for row in result:
                    # SHOW DATABASES returns: created_on, name, is_default, is_current, origin, owner, comment, options, retention_time
                    db_name = str(row[1]) if row and len(row) > 1 else None
                    if db_name:
                        dbs.add(db_name)
            
            engine.dispose()
            return {"datasource": datasource, "connection_id": connection_id, "databases": sorted(dbs)}
        except Exception as e:
            logger.error(f"Failed to list Snowflake databases: {e}")
            return {"datasource": datasource, "connection_id": connection_id, "databases": [], "error": str(e)}

    # For BigQuery, use the SDK to get the project ID
    if datasource.lower() == "bigquery":
        try:
            project = creds.get("project_id")
            if not project:
                # Try to extract project from service account json
                sa_json = creds.get("service_account_json")
                if sa_json:
                    if isinstance(sa_json, str):
                        try:
                            import json
                            info = json.loads(sa_json)
                            project = info.get("project_id")
                        except: pass
                    elif isinstance(sa_json, dict):
                        project = sa_json.get("project_id")
            
            if not project:
                # Fallback to current project from SDK/ADC
                try:
                    from google.cloud import bigquery
                    client = bigquery.Client()
                    project = client.project
                except: pass
                
            return {"datasource": datasource, "connection_id": connection_id, "databases": [project] if project else []}
        except Exception as e:
            logger.error(f"Failed to list BigQuery projects: {e}")
            return {"datasource": datasource, "connection_id": connection_id, "databases": [], "error": str(e)}
    
    # For other datasources, extract from tables
    discovery = _discover_tables(datasource, creds, None)
    tables = discovery.get("tables", [])
    dbs: set[str] = set()
    for t in tables:
        db = t.get("catalog") or t.get("database") or ""
        if db:
            dbs.add(db)
    return {"datasource": datasource, "connection_id": connection_id, "databases": sorted(dbs)}


@router.get("/{datasource}/connections/{connection_id}/schemas")
def list_schemas(
    datasource: str,
    connection_id: str,
    database: str = Query(..., description="Database/catalog name"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List schemas in a database for allowlist selection."""
    _require_connection_access(datasource, connection_id, current_user)
    user_scope = _discovery_user_scope(connection_id, current_user)
    schema_cache_extra = f"{database.lower()}:{user_scope}"
    cached_schemas = _get_cached_discovery_list("schemas", datasource, connection_id, schema_cache_extra)
    if cached_schemas is not None:
        return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": cached_schemas}
    creds = _get_creds(datasource, connection_id)

    # For Databricks, list schemas in the catalog
    if datasource.lower() == "databricks":
        try:
            from app.services.databricks_api import _normalize_hostname, _safe_sql_ident
            import requests
            
            host = creds.get("host") or creds.get("server_hostname")
            token = creds.get("token") or creds.get("access_token")
            if not host or not token:
                return {"datasource": datasource, "connection_id": connection_id, "schemas": []}
                
            base_url = _normalize_hostname(host)
            headers = {"Authorization": f"Bearer {token}"}
            
            schemas_url = f"{base_url}/api/2.1/unity-catalog/schemas"
            params: dict[str, Any] = {"catalog_name": database}
            raw_schemas: list[str] = []
            rest_ok = False
            while True:
                resp = requests.get(schemas_url, headers=headers, params=params, timeout=15)
                if resp.status_code != 200:
                    rest_ok = False
                    logger.warning(f"Databricks schemas API failed (HTTP {resp.status_code}), falling back to SQL SHOW SCHEMAS")
                    break
                rest_ok = True
                data = resp.json()
                for s in data.get("schemas", []):
                    if isinstance(s, dict) and s.get("name"):
                        raw_schemas.append(str(s["name"]))
                next_token = data.get("next_page_token")
                if not next_token:
                    break
                params = {"catalog_name": database, "page_token": next_token}
            if rest_ok:
                schemas = sorted(set(raw_schemas))
                _set_cached_discovery_list("schemas", datasource, connection_id, schemas, schema_cache_extra)
                return {"datasource": datasource, "connection_id": connection_id, "schemas": schemas}

            from app.services.integrations.databricks import normalize_databricks_payload
            from databricks import sql  # type: ignore

            p = normalize_databricks_payload(creds)
            with sql.connect(
                server_hostname=p["server_hostname"],
                http_path=p.get("http_path") or "",
                access_token=p["access_token"],
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute(f"SHOW SCHEMAS IN {_safe_sql_ident(database)}")
                    rows = cur.fetchall()
                    cols = [str(col[0]).lower() for col in (cur.description or [])]
            name_idx = cols.index("databasename") if "databasename" in cols else 0
            schemas = sorted(
                {str(row[name_idx]) for row in rows if row and len(row) > name_idx and row[name_idx]}
            )
            _set_cached_discovery_list("schemas", datasource, connection_id, schemas, schema_cache_extra)
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": schemas}
        except Exception as e:
            logger.error(f"Failed to list Databricks schemas: {e}")
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": []}

    # For Snowflake, query schemas directly
    if datasource.lower() == "snowflake":
        try:
            from app.services.integrations.snowflake import normalize_snowflake_payload
            from sqlalchemy import create_engine, text
            from urllib.parse import quote_plus
            
            p = normalize_snowflake_payload(creds)
            account = p.get("account", "")
            user = quote_plus(p.get("user", ""))
            password = quote_plus(p.get("password", ""))
            warehouse = quote_plus(p.get("warehouse", "")) if p.get("warehouse") else ""
            role = quote_plus(p.get("role", "")) if p.get("role") else ""
            
            conn_str_parts = [f"snowflake://{user}:{password}@{account}"]
            if warehouse:
                conn_str_parts.append(f"?warehouse={warehouse}")
            if role:
                conn_str_parts.append(f"&role={role}" if "?" in conn_str_parts[-1] else f"?role={role}")
            
            conn_str = "".join(conn_str_parts)
            engine = create_engine(conn_str)
            
            schemas: set[str] = set()
            with engine.connect() as conn:
                # Use quoted database name to handle special characters or case sensitivity
                result = conn.execute(text(f'SHOW SCHEMAS IN DATABASE "{database}"'))
                for row in result:
                    # SHOW SCHEMAS returns: created_on, name, is_default, is_current, database_name, owner, comment, options, retention_time
                    schema_name = str(row[1]) if row and len(row) > 1 else None
                    if schema_name:
                        schemas.add(schema_name)
            
            engine.dispose()
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": sorted(schemas)}
        except Exception as e:
            logger.error(f"Failed to list Snowflake schemas for database {database}: {e}")
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": []}

    # For BigQuery, use the SDK to list datasets (schemas)
    if datasource.lower() == "bigquery":
        try:
            from google.cloud import bigquery
            from google.oauth2 import service_account
            
            # Use the passed database as the project ID
            project = database
            sa_json = creds.get("service_account_json")
            
            logger.info(f"Listing BigQuery datasets for project: {project}")
            
            if sa_json:
                if isinstance(sa_json, str):
                    info = json.loads(sa_json)
                else:
                    info = sa_json
                credentials = service_account.Credentials.from_service_account_info(info)
                client = bigquery.Client(project=project, credentials=credentials)
                logger.info("Using provided service account credentials for client initialization.")
            else:
                client = bigquery.Client(project=project)
                logger.info("Using default credentials (ADC) for client initialization.")
                
            datasets = list(client.list_datasets())
            schemas = [d.dataset_id for d in datasets]
            logger.info(f"Discovery: Found {len(schemas)} datasets for project {project}")
            
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": sorted(schemas)}
        except Exception as e:
            msg = str(e)
            logger.error(f"Failed to list BigQuery datasets for project {database}: {msg}", exc_info=True)
            return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": [], "error": msg}

    # For other datasources, extract from tables
    discovery = _discover_tables(datasource, creds, None)
    tables = discovery.get("tables", [])
    schemas: set[str] = set()
    for t in tables:
        db = t.get("catalog") or t.get("database") or ""
        if db and db.lower() == database.lower():
            sch = t.get("schema", "")
            if sch:
                schemas.add(sch)
    return {"datasource": datasource, "connection_id": connection_id, "database": database, "schemas": sorted(schemas)}


@router.get("/{datasource}/connections/{connection_id}/tables")
def list_tables(
    datasource: str,
    connection_id: str,
    database: str = Query(..., description="Database/catalog name"),
    schema: str | None = Query(None, description="Optional schema name to filter tables"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List tables in a database (and optionally a schema) for scope UI."""
    _require_connection_access(datasource, connection_id, current_user)
    creds = _get_creds(datasource, connection_id)
    user_scope = _discovery_user_scope(connection_id, current_user)
    cache_id = f"{datasource}:{connection_id}:{user_scope}" if user_scope else f"{datasource}:{connection_id}"
    discovery = _discover_tables(
        datasource,
        creds,
        schema,
        database=database,
        cache_key=cache_id,
    )
    tables = discovery.get("tables", [])
    out: list[str] = []
    items: list[dict[str, Any]] = []
    for t in tables:
        db = (t.get("catalog") or t.get("database") or "").strip()
        if not db or db.lower() != database.lower():
            continue
        sch = (t.get("schema") or "").strip()
        if schema is not None and schema and sch and sch.lower() != schema.lower():
            continue
        name = str(t.get("table_name") or t.get("name") or "").strip()
        if name.count(".") >= 2:
            name = name.split(".")[-1]
        if name:
            out.append(name)
            items.append(
                {
                    "name": name,
                    "database": db,
                    "schema": sch or (schema or ""),
                    "table_type": str(t.get("table_type") or t.get("type") or "TABLE"),
                    "owner": t.get("owner"),
                }
            )

    items.sort(key=lambda item: item["name"])
    return {
        "datasource": datasource,
        "connection_id": connection_id,
        "database": database,
        "schema": schema,
        "tables": sorted(out),
        "items": items,
        "count": len(out),
    }


@router.get("/{datasource}/connections/{connection_id}/dashboards")
async def list_connection_dashboards(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List dashboards for a BI tool connection (``bi_*`` datasources only)."""
    ds = datasource.strip().lower()
    if not is_bi_datasource(ds):
        raise HTTPException(
            status_code=400,
            detail="Dashboard listing on this path is for BI tool connections only.",
        )

    conn = get_connections_store().get_connection(ds, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, ds, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")

    creds = get_secret_store().load_secret(ds, connection_id)
    if not creds:
        return {"dashboards": [], "error": "Save credentials first."}

    # Return full catalog for scope setup — do not pre-filter by saved allowed_dashboards
    # (that would only show already-selected items). KPI/runtime flows filter client-side.
    boards, err = await fetch_bi_dashboards(ds, creds)
    if not RbacScopeService.is_super_admin(current_user):
        filtered = []
        for b in boards:
            did = str(b.get("id") or b.get("value") or "")
            if did and RbacScopeService.dashboard_allowed(current_user, ds, connection_id, did):
                filtered.append(b)
        boards = filtered

    return {"dashboards": boards, "error": err}


@router.get("/{datasource}/connections/{connection_id}/looker-studio/dry-run")
async def looker_studio_dry_run(
    datasource: str,
    connection_id: str,
    report_id: str | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Dry-run Looker Studio: raw API samples + parsed metadata (no KPI job).
    Only for ``bi_looker_studio`` connections.
    """
    ds = datasource.strip().lower()
    if ds != "bi_looker_studio":
        raise HTTPException(
            status_code=400,
            detail="Dry-run is only available for bi_looker_studio connections.",
        )

    conn = get_connections_store().get_connection(ds, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, ds, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")

    creds = get_secret_store().load_secret(ds, connection_id)
    if not creds or not (creds.get("looker_studio_refresh_token") or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Complete Looker Studio OAuth and save credentials first.",
        )

    from app.services.bi_connectors.looker_studio.asset_client import LookerStudioAssetClient
    from app.services.bi_connectors.looker_studio.metadata_extractor import LookerStudioMetadataExtractor
    from app.services.bi_connectors.looker_studio.parsers import asset_to_datasource, asset_to_report
    from app.services.bi_connectors.looker_studio.kpi_analyzer import widgets_from_metadata

    client = LookerStudioAssetClient(
        oauth_client_id=creds.get("looker_studio_oauth_client_id") or "",
        oauth_client_secret=creds.get("looker_studio_oauth_client_secret") or "",
        refresh_token=creds.get("looker_studio_refresh_token") or "",
    )

    report_assets, report_err = await client.search_assets("REPORT")
    ds_assets, ds_err = await client.search_assets("DATA_SOURCE")

    out: dict[str, Any] = {
        "connection_id": connection_id,
        "connection_name": conn.get("connection_name"),
        "errors": {"reports": report_err, "datasources": ds_err},
        "counts": {
            "reports": len(report_assets),
            "datasources": len(ds_assets),
        },
        "parsed_reports": [asset_to_report(a) for a in report_assets],
        "parsed_datasources": [asset_to_datasource(a) for a in ds_assets],
        "raw_api_sample": {
            "report": report_assets[0] if report_assets else None,
            "datasource": ds_assets[0] if ds_assets else None,
        },
    }

    if report_id:
        extractor = LookerStudioMetadataExtractor(client, bi_creds=creds)
        meta = await extractor.extract_dashboard_metadata(report_id)
        out["report_id"] = report_id
        out["report_metadata"] = meta.to_dict()
        out["widget_preview"] = widgets_from_metadata(meta)

    return out


@router.get("/{datasource}/connections/{connection_id}/bi-dashboards")
async def list_bi_dashboards_for_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    List Looker + Looker Studio dashboards for a GCP (bigquery) connection.
    BI credentials are stored on the same connection secret as warehouse credentials.
    """
    ds = datasource.strip().lower()
    if ds not in ("bigquery", "bq"):
        raise HTTPException(
            status_code=400,
            detail="BI dashboard discovery is only supported for GCP (bigquery) connections.",
        )

    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")

    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")

    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        return {
            "looker": [],
            "looker_studio": [],
            "errors": {
                "looker": "Save GCP and BI credentials first.",
                "looker_studio": "Save GCP and BI credentials first.",
            },
            "configured": {"looker": False, "looker_studio": False},
        }

    from app.services.gcp_bi_dashboards import list_gcp_bi_dashboards

    payload = await list_gcp_bi_dashboards(creds)

    if not RbacScopeService.is_super_admin(current_user):
        for key in ("looker", "looker_studio"):
            filtered = []
            for b in payload.get(key) or []:
                did = str(b.get("id") or b.get("value") or "")
                if did and RbacScopeService.dashboard_allowed(
                    current_user, datasource, connection_id, did
                ):
                    filtered.append(b)
            payload[key] = filtered

    return payload


@router.get("/{datasource}/connections/{connection_id}/looker-studio/oauth/status")
def looker_studio_oauth_status_for_datasource(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Whether Looker Studio OAuth is configured (BI Looker Studio connections)."""
    ds = datasource.strip().lower()
    if ds != "bi_looker_studio":
        raise HTTPException(status_code=400, detail="OAuth status is only for bi_looker_studio connections.")
    conn = get_connections_store().get_connection(ds, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, ds, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    creds = get_secret_store().load_secret(ds, connection_id)
    from app.services.looker_studio_oauth import oauth_redirect_uri, studio_oauth_status

    st = studio_oauth_status(creds)
    return {
        **st,
        "redirect_uri": oauth_redirect_uri(),
        "scopes": "https://www.googleapis.com/auth/datastudio.readonly",
    }


@router.get("/bigquery/connections/{connection_id}/looker-studio/oauth/status")
def looker_studio_oauth_status(
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Legacy: GCP warehouse connection Looker Studio OAuth (prefer bi_looker_studio)."""
    conn = get_connections_store().get_connection("bigquery", connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, "bigquery", connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    creds = get_secret_store().load_secret("bigquery", connection_id)
    from app.services.looker_studio_oauth import oauth_redirect_uri, studio_oauth_status

    st = studio_oauth_status(creds)
    return {
        **st,
        "redirect_uri": oauth_redirect_uri(),
        "scopes": "https://www.googleapis.com/auth/datastudio.readonly",
    }


@router.post("/{datasource}/connections/{connection_id}/looker-studio/oauth/start")
def looker_studio_oauth_start_for_datasource(
    datasource: str,
    connection_id: str,
    body: LookerStudioOAuthStartBody,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Begin Google OAuth for a ``bi_looker_studio`` connection."""
    ds = datasource.strip().lower()
    if ds != "bi_looker_studio":
        raise HTTPException(status_code=400, detail="OAuth start is only for bi_looker_studio connections.")
    conn = get_connections_store().get_connection(ds, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, ds, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")

    incoming: dict[str, Any] = {}
    if body.oauth_client_id and body.oauth_client_id.strip():
        incoming["looker_studio_oauth_client_id"] = body.oauth_client_id.strip()
    if body.oauth_client_secret and body.oauth_client_secret.strip():
        incoming["looker_studio_oauth_client_secret"] = body.oauth_client_secret.strip()
    if incoming:
        merged = _merge_credential_payload(ds, connection_id, incoming)
        get_secret_store().save_secret(
            ds, normalize_bi_credentials(ds, merged), connection_id=connection_id
        )
    merged = get_secret_store().load_secret(ds, connection_id) or {}

    client_id = (merged.get("looker_studio_oauth_client_id") or "").strip()
    client_secret = (merged.get("looker_studio_oauth_client_secret") or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400,
            detail="Enter Looker Studio OAuth client ID and secret, then try again.",
        )

    from app.services.looker_studio_oauth import (
        build_authorization_url,
        build_oauth_state,
        oauth_redirect_uri,
    )

    user_id = str(current_user.user_id or current_user.username or "")
    state = build_oauth_state(connection_id=connection_id, user_id=user_id, datasource=ds)
    redirect_uri = oauth_redirect_uri(request_base_url=str(request.base_url))
    url = build_authorization_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
    )
    return {"authorization_url": url, "redirect_uri": redirect_uri}


@router.post("/bigquery/connections/{connection_id}/looker-studio/oauth/start")
def looker_studio_oauth_start(
    connection_id: str,
    body: LookerStudioOAuthStartBody,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """
    Legacy: Begin Google OAuth on a bigquery warehouse connection.
    """
    conn = get_connections_store().get_connection("bigquery", connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, "bigquery", connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")

    incoming: dict[str, Any] = {}
    if body.oauth_client_id and body.oauth_client_id.strip():
        incoming["looker_studio_oauth_client_id"] = body.oauth_client_id.strip()
    if body.oauth_client_secret and body.oauth_client_secret.strip():
        incoming["looker_studio_oauth_client_secret"] = body.oauth_client_secret.strip()
    if incoming:
        merged = _merge_credential_payload("bigquery", connection_id, incoming)
        c = get_connector("bigquery")
        if c:
            get_secret_store().save_secret(
                "bigquery", c.normalize(merged), connection_id=connection_id
            )
    merged = get_secret_store().load_secret("bigquery", connection_id) or {}

    client_id = (merged.get("looker_studio_oauth_client_id") or "").strip()
    client_secret = (merged.get("looker_studio_oauth_client_secret") or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400,
            detail="Enter Looker Studio OAuth client ID and secret, then try again.",
        )

    from app.services.looker_studio_oauth import (
        build_authorization_url,
        build_oauth_state,
        oauth_redirect_uri,
    )

    user_id = str(current_user.user_id or current_user.username or "")
    state = build_oauth_state(connection_id=connection_id, user_id=user_id)
    redirect_uri = oauth_redirect_uri(request_base_url=str(request.base_url))
    url = build_authorization_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
    )
    return {"authorization_url": url, "redirect_uri": redirect_uri}


@router.get("/bigquery/looker-studio/oauth/callback")
async def looker_studio_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    """Google OAuth redirect target; persists refresh token and sends user back to Integrations."""
    from app.services.looker_studio_oauth import (
        exchange_code_for_tokens,
        frontend_integrations_return_url,
        oauth_redirect_uri,
        parse_oauth_state,
    )

    connection_id = ""
    try:
        if error:
            raise ValueError(error)
        if not code or not state:
            raise ValueError("Missing authorization code or state")
        payload = parse_oauth_state(state)
        connection_id = str(payload["cid"])
        ds = str(payload.get("ds") or "bi_looker_studio")
        creds = get_secret_store().load_secret(ds, connection_id) or {}
        client_id = (creds.get("looker_studio_oauth_client_id") or "").strip()
        client_secret = (creds.get("looker_studio_oauth_client_secret") or "").strip()
        if not client_id or not client_secret:
            raise ValueError("OAuth client credentials not found for this connection")

        redirect_uri = oauth_redirect_uri(request_base_url=str(request.base_url))
        tokens = await exchange_code_for_tokens(
            code=code,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
        )
        merged = _merge_credential_payload(
            ds,
            connection_id,
            {
                "looker_studio_refresh_token": tokens.get("refresh_token"),
                "looker_studio_oauth_connected_at": time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
                ),
            },
        )
        if is_bi_datasource(ds):
            normalized = normalize_bi_credentials(ds, merged)
        else:
            c = get_connector("bigquery")
            normalized = c.normalize(merged) if c else merged
        get_secret_store().save_secret(ds, normalized, connection_id=connection_id)

        return RedirectResponse(
            frontend_integrations_return_url(
                connection_id=connection_id,
                status="success",
                datasource=ds,
            ),
            status_code=302,
        )
    except Exception as e:
        logger.warning("Looker Studio OAuth callback failed: %s", e)
        cid = connection_id or "unknown"
        return RedirectResponse(
            frontend_integrations_return_url(
                connection_id=cid,
                status="error",
                message=str(e)[:200],
            ),
            status_code=302,
        )


@router.get("/{datasource}/connections/{connection_id}/scope")
def get_scope(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Get saved scope (allowed databases/schemas)."""
    _require_connection_access(datasource, connection_id, current_user)
    scope = get_connections_store().get_scope(datasource, connection_id)
    if not scope:
        raise HTTPException(status_code=404, detail="Connection not found.")

    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="UPDATE_SCOPE",
        resource_type="CONNECTION",
        resource_id=connection_id,
        details={"datasource": datasource}
    )
    return scope


@router.put("/{datasource}/connections/{connection_id}/scope")
def put_scope(
    datasource: str,
    connection_id: str,
    body: ScopePayload,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Save scope (allowed databases/schemas)."""
    _require_connection_access(datasource, connection_id, current_user)
    scope = get_connections_store().save_scope(
        datasource,
        connection_id,
        scope_enabled=body.scope_enabled,
        allowed_databases=body.allowed_databases,
        allowed_schemas=body.allowed_schemas,
        allowed_tables=body.allowed_tables,
        allowed_dashboards=body.allowed_dashboards,
    )

    if not scope:
        raise HTTPException(status_code=404, detail="Connection not found.")

    _clear_cached_discovery_list(datasource, connection_id)

    try:
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().invalidate_prefix(f"discovery:{datasource}:{connection_id}")
        get_connections_store().update_catalog_metadata(
            datasource,
            connection_id,
            scan_status="stale",
        )
    except Exception:
        pass

    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="UPDATE_SCOPE",
        resource_type="CONNECTION",
        resource_id=connection_id,
        details={"datasource": datasource}
    )
    return scope


@router.get("/{datasource}/connections/{connection_id}/visible-tables")
def get_visible_tables(
    datasource: str, 
    connection_id: str,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """Return tables visible for this connection (filtered by both connection-level scope AND user-level scope).
    Only returns data if the connection has been successfully tested (test_status == 'connected')."""
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    
    conn_name = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, datasource, connection_id, conn_name):
        return {
            "datasource": datasource,
            "connection_id": connection_id,
            "tables": [],
            "count": 0,
            "message": "Access denied to this connection.",
        }

    if conn.get("test_status") != "connected":
        return {
            "datasource": datasource,
            "connection_id": connection_id,
            "tables": [],
            "count": 0,
            "message": "Connection must be tested successfully before tables are visible. Test the connection in Integrations.",
        }
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        return {"datasource": datasource, "connection_id": connection_id, "tables": [], "count": 0}
    user_scope_catalogs, user_scope_schema_keys = (
        RbacScopeService.user_derived_assets_from_table_scope_for_connection(
            current_user, datasource, connection_id, conn_name
        )
    )
    scoped_conn = dict(conn)
    scoped_conn["allowed_databases"] = sorted(
        set(conn.get("allowed_databases") or []) | user_scope_catalogs
    )
    scoped_conn["allowed_schemas"] = sorted(
        set(conn.get("allowed_schemas") or []) | user_scope_schema_keys
    )

    from app.services.catalog.connection_scope_filter import workspace_native_requires_scope

    if workspace_native_requires_scope(scoped_conn):
        return {
            "datasource": datasource,
            "connection_id": connection_id,
            "tables": [],
            "count": 0,
            "message": "Select catalogs, schemas, or tables in Integrations -> Scope first.",
        }

    from app.services.catalog.scoped_discovery_service import discover_tables_for_connection

    ckey = f"{datasource}:{connection_id}"
    out = discover_tables_for_connection(
        datasource,
        creds,
        scoped_conn,
        cache_key=ckey,
    )

    def _table_fqn(trow: dict[str, Any]) -> str:
        db = (trow.get("catalog") or trow.get("database") or "").strip()
        sch = (trow.get("schema") or "").strip()
        raw = (trow.get("table_name") or trow.get("name") or "").strip()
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

    user_filtered: list[dict[str, Any]] = []
    if RbacScopeService.is_super_admin(current_user):
        user_filtered = out
    else:
        for t in out:
            fqn = _table_fqn(t)
            if fqn and RbacScopeService.table_allowed(
                current_user, datasource, connection_id, conn_name, fqn
            ):
                user_filtered.append(t)

    normalized: list[dict[str, Any]] = []
    for t in user_filtered:
        fqn = _table_fqn(t)
        if not fqn:
            continue
        row = dict(t)
        row["table_name"] = fqn
        normalized.append(row)

    total_count = len(normalized)
    # Cache count for dashboard
    try:
        get_connections_store().update_inventory_count(datasource, connection_id, total_count)
    except Exception as e:
        logger.warning(f"Failed to update connection inventory count: {e}")

    return {"datasource": datasource, "connection_id": connection_id, "tables": normalized, "count": total_count}




@router.post("/{datasource}/connections/{connection_id}/activate")
def activate_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Set this connection as the active default for the datasource."""
    _require_connection_access(datasource, connection_id, current_user)
    from app.core.config import get_settings
    env = get_settings().environment.value
    get_connections_store().set_active_connection(datasource, env, connection_id)
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")

    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="ACTIVATE_CONNECTION",
        resource_type="CONNECTION",
        resource_id=connection_id,
        details={"datasource": datasource}
    )
    return conn


@router.post("/{datasource}/connections/{connection_id}/deactivate")
def deactivate_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Deactivate this connection."""
    _require_connection_access(datasource, connection_id, current_user)
    from app.core.config import get_settings
    env = get_settings().environment.value
    store = get_connections_store()
    if hasattr(store, "deactivate_connection_by_id"):
        conn = store.deactivate_connection_by_id(datasource, connection_id)
    else:
        store.set_active_connection(datasource, env, None)
        conn = store.get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")

    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="DEACTIVATE_CONNECTION",
        resource_type="CONNECTION",
        resource_id=connection_id,
        details={"datasource": datasource}
    )
    return conn


@router.get("/{datasource}/active-connection")
def get_active_connection(
    datasource: str,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """Get the active connection id and metadata for the datasource.
    Frontend uses this to gate visibility: only show data when connection is tested (test_status == 'connected')."""
    from app.core.config import get_settings
    env = get_settings().environment.value
    cid = get_connections_store().get_active_connection_id(datasource, env)
    conn = get_connections_store().get_connection(datasource, cid) if cid else None
    
    if conn and not RbacScopeService.is_super_admin(current_user):
        cname = (conn.get("connection_name") or "").strip() or None
        if not RbacScopeService.connection_allowed(current_user, datasource, cid, cname):
            return {
                "datasource": datasource,
                "active_connection_id": None,
                "connection": None,
                "is_tested": False,
            }

    return {
        "datasource": datasource,
        "active_connection_id": cid,
        "connection": conn,
        "is_tested": conn.get("test_status") == "connected" if conn else False,
    }

