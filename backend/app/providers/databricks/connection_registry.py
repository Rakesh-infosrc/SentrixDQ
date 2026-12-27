"""Connection metadata and credential resolution for Databricks dashboard queries.

Resolution order for SQL warehouse credentials:
1. Local encrypted credentials file (dev / bootstrap cache)
2. ``control.connection_secrets`` row in the connection catalog
3. Databricks Secret Scope REST fetch using host + token from step 1 or metadata

Connection metadata is loaded from ``backend/data/databricks_connections.json``
(minimal registry: id, catalog_name, test status). Scoped catalogs/schemas/tables
live in ``control.connection_scopes`` Delta. Table configs live in ``config.table_configs``.
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import datetime, timezone
from typing import Any

import requests

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.control_plane_store import (
    bootstrap_get_connection,
    bootstrap_load_credentials,
    clear_discovery_cache,
)
from app.providers.databricks.legacy.connections_store import (
    get_connection as store_get_connection,
    list_connections as store_list_connections,
)
from app.providers.databricks.sql_client import DatabricksSqlClient, quote_fqn, quote_identifier
from app.services.integrations.databricks import normalize_databricks_payload

logger = logging.getLogger(__name__)

_CONNECTOR = "databricks"


def list_databricks_connection_ids(*, only_active: bool = True) -> list[str]:
    """Return onboarded Databricks connection ids (Delta-primary)."""
    conns = store_list_connections(_CONNECTOR)
    if only_active:
        conns = [c for c in conns if c.get("is_active", True)]
    return [str(c["id"]) for c in conns if c.get("id")]


def normalize_scope_connection_ids(connection_ids: list[str] | None) -> list[str]:
    """Return explicit connection ids only — never expand to all registry connections."""
    if connection_ids:
        return [str(c) for c in connection_ids if c]
    return []


def resolve_catalog_name(connection_id: str, connector: str = _CONNECTOR) -> str | None:
    """Resolve catalog_name for a connection from the application registry."""
    from app.providers.databricks.control_plane_store import catalog_for_connection

    return catalog_for_connection(connection_id, connector)


def _local_credentials(connector: str, connection_id: str) -> dict[str, Any] | None:
    raw = bootstrap_load_credentials(connector, connection_id)
    return dict(raw) if raw else None


def _secret_scope_name(connection_id: str) -> str:
    settings = get_databricks_settings()
    clean = "".join(ch.lower() if ch.isalnum() else "_" for ch in connection_id)
    clean = "_".join(part for part in clean.split("_") if part)
    return f"{settings.secret_scope_prefix}_{clean}"


def _secret_key(connector: str) -> str:
    return f"{connector}_credentials"


def _fetch_secret_scope_value(*, host: str, token: str, scope: str, key: str) -> dict[str, Any] | None:
    settings = get_databricks_settings()
    hostname = str(host).strip().removeprefix("https://").removeprefix("http://").strip("/")
    if not hostname or not token:
        return None
    try:
        response = requests.get(
            f"https://{hostname}/api/2.0/secrets/get",
            headers={"Authorization": f"Bearer {token}"},
            params={"scope": scope, "key": key},
            timeout=settings.request_timeout_seconds,
        )
        if response.status_code != 200:
            logger.debug(
                "[connection-registry] secret scope fetch failed scope=%s status=%s",
                scope,
                response.status_code,
            )
            return None
        payload = response.json()
        raw = payload.get("value")
        if not raw:
            return None
        decoded = base64.b64decode(str(raw)).decode("utf-8")
        parsed = json.loads(decoded)
        return parsed if isinstance(parsed, dict) else None
    except Exception as exc:
        logger.debug("[connection-registry] secret scope fetch error scope=%s: %s", scope, exc)
        return None


def _read_connection_secret_ref(
    *,
    catalog: str,
    client: DatabricksSqlClient,
    connection_id: str,
    connector: str,
) -> dict[str, Any] | None:
    fqn = quote_fqn(catalog, "control", "connection_secrets")
    row = client.fetch_one(
        f"SELECT {quote_identifier('secret_scope')}, {quote_identifier('secret_key')}, "
        f"{quote_identifier('document_json')} "
        f"FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
        f"AND {quote_identifier('connector')} = ? LIMIT 1",
        (connection_id, connector),
    )
    if not row:
        return None
    doc: dict[str, Any] = {}
    raw_doc = row.get("document_json")
    if raw_doc:
        try:
            parsed = json.loads(str(raw_doc))
            if isinstance(parsed, dict):
                doc = parsed
        except Exception:
            doc = {}
    scope = row.get("secret_scope") or doc.get("secret_scope")
    key = row.get("secret_key") or doc.get("secret_key")
    if not scope or not key:
        return None
    return {"secret_scope": str(scope), "secret_key": str(key), **doc}


def _read_connection_from_delta(
    *,
    catalog: str,
    client: DatabricksSqlClient,
    connection_id: str,
) -> dict[str, Any] | None:
    fqn = quote_fqn(catalog, "control", "connections")
    row = client.fetch_one(
        f"SELECT {quote_identifier('document_json')} FROM {fqn} "
        f"WHERE {quote_identifier('id')} = ? LIMIT 1",
        (connection_id,),
    )
    if not row:
        return None
    raw = row.get("document_json")
    if not raw:
        return None
    try:
        doc = json.loads(str(raw))
    except Exception:
        return None
    return doc if isinstance(doc, dict) else None


def get_connection_metadata(connection_id: str, datasource: str = _CONNECTOR) -> dict[str, Any]:
    """Load connection metadata from the application registry."""
    registry = bootstrap_get_connection(connection_id)
    if registry:
        return registry
    legacy = store_get_connection(datasource, connection_id)
    if legacy:
        return legacy
    raise RuntimeError(f"Unknown Databricks connection_id={connection_id}")


def resolve_connection_credentials(
    connection_id: str,
    connector: str = _CONNECTOR,
) -> dict[str, Any]:
    """Resolve warehouse host, http_path, and token — workspace identity first in native mode."""
    from app.services.databricks.workspace_identity import (
        WORKSPACE_CONNECTION_ID,
        is_workspace_identity_active,
        resolve_sql_credentials,
    )

    if is_workspace_identity_active() and connection_id == WORKSPACE_CONNECTION_ID:
        creds = resolve_sql_credentials()
        return normalize_databricks_payload(creds)

    bootstrap = normalize_databricks_payload(dict(_local_credentials(connector, connection_id) or {}))
    if not (bootstrap.get("server_hostname") and bootstrap.get("http_path") and bootstrap.get("access_token")):
        from app.providers.databricks.secrets_adapter import _RUNTIME_SECRETS, _load_platform_secret

        platform_raw = _RUNTIME_SECRETS.get(f"{connector}:{connection_id}") or _load_platform_secret(
            connector, connection_id
        )
        if platform_raw:
            bootstrap = normalize_databricks_payload(dict(platform_raw))
    if bootstrap.get("server_hostname") and bootstrap.get("http_path") and bootstrap.get("access_token"):
        return bootstrap

    meta = get_connection_metadata(connection_id, connector)
    catalog = str(meta.get("catalog_name") or "").strip()
    if not catalog:
        raise RuntimeError(f"Connection {connection_id} is missing catalog_name")

    host = bootstrap.get("server_hostname") or meta.get("host")
    token = bootstrap.get("access_token")
    http_path = bootstrap.get("http_path")

    if host and token and http_path:
        client = DatabricksSqlClient(
            server_hostname=str(host),
            http_path=str(http_path),
            access_token=str(token),
        )
        ref = _read_connection_secret_ref(
            catalog=catalog,
            client=client,
            connection_id=connection_id,
            connector=connector,
        )
        if ref:
            scope_payload = _fetch_secret_scope_value(
                host=str(host),
                token=str(token),
                scope=str(ref["secret_scope"]),
                key=str(ref["secret_key"]),
            )
            if scope_payload:
                creds = normalize_databricks_payload(scope_payload)
                if creds.get("server_hostname") and creds.get("http_path") and creds.get("access_token"):
                    return creds

    missing = [
        name
        for name, value in {
            "host": bootstrap.get("server_hostname"),
            "http_path": bootstrap.get("http_path"),
            "access_token": bootstrap.get("access_token"),
        }.items()
        if not value
    ]
    raise RuntimeError(
        f"Incomplete Databricks credentials for connection {connection_id}: "
        + ", ".join(missing)
        + ". Save credentials via Integrations."
    )


def sql_client_for_connection(connection_id: str, connector: str = _CONNECTOR) -> DatabricksSqlClient:
    from app.services.databricks.workspace_identity import (
        WORKSPACE_CONNECTION_ID,
        is_workspace_identity_active,
        resolve_sql_credentials,
    )

    if is_workspace_identity_active() and connection_id == WORKSPACE_CONNECTION_ID:
        creds = normalize_databricks_payload(resolve_sql_credentials(prefer_user=False))
    else:
        creds = resolve_connection_credentials(connection_id, connector)
    return DatabricksSqlClient(
        server_hostname=str(creds["server_hostname"]),
        http_path=str(creds["http_path"]),
        access_token=str(creds["access_token"]),
    )


def persist_connection_secret_ref(
    *,
    connection_id: str,
    connector: str,
    credentials: dict[str, Any],
    catalog: str | None = None,
) -> None:
    """Write secret reference to control.connection_secrets and upload to Secret Scope."""
    creds = normalize_databricks_payload(dict(credentials))
    host = creds.get("server_hostname")
    http_path = creds.get("http_path")
    token = creds.get("access_token")
    if not host or not http_path or not token:
        return

    scope = _secret_scope_name(connection_id)
    key = _secret_key(connector)
    settings = get_databricks_settings()
    hostname = str(host).strip().removeprefix("https://").removeprefix("http://").strip("/")

    try:
        requests.post(
            f"https://{hostname}/api/2.0/secrets/scopes/create",
            headers={"Authorization": f"Bearer {token}"},
            json={"scope": scope},
            timeout=settings.request_timeout_seconds,
        )
        encoded = json.dumps(credentials, separators=(",", ":"))
        requests.post(
            f"https://{hostname}/api/2.0/secrets/put",
            headers={"Authorization": f"Bearer {token}"},
            json={"scope": scope, "key": key, "string_value": encoded},
            timeout=settings.request_timeout_seconds,
        )
    except Exception as exc:
        logger.debug("[connection-registry] secret scope upload skipped id=%s: %s", connection_id, exc)

    meta = bootstrap_get_connection(connection_id) or store_get_connection(connector, connection_id) or {}
    cat = catalog or str(meta.get("catalog_name") or "").strip()
    if not cat:
        return

    client = DatabricksSqlClient(
        server_hostname=str(host),
        http_path=str(http_path),
        access_token=str(token),
    )
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "connection_id": connection_id,
        "connector": connector,
        "secret_scope": scope,
        "secret_key": key,
        "secret_type": "json",
        "version": "1",
        "last_changed": now,
    }
    fqn = quote_fqn(cat, "control", "connection_secrets")
    row = {
        "connection_id": connection_id,
        "connector": connector,
        "secret_scope": scope,
        "secret_key": key,
        "secret_type": "json",
        "version": "1",
        "last_changed": now,
        "document_json": json.dumps(doc, separators=(",", ":")),
    }
    columns = list(row.keys())
    delete_sql = (
        f"DELETE FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
        f"AND {quote_identifier('connector')} = ?"
    )
    column_sql = ", ".join(quote_identifier(c) for c in columns)
    placeholders = ", ".join("?" for _ in columns)
    insert_sql = f"INSERT INTO {fqn} ({column_sql}) VALUES ({placeholders})"
    try:
        client.execute(f"CREATE SCHEMA IF NOT EXISTS `{cat}`.`control`")
        from app.providers.databricks.control_plane_store import ensure_control_config_schema

        ensure_control_config_schema(cat, client)
        client.execute(delete_sql, (connection_id, connector))
        client.execute(insert_sql, tuple(row[c] for c in columns))
        logger.info(
            "[connection-registry] connection_secrets upserted id=%s catalog=%s scope=%s",
            connection_id,
            cat,
            scope,
        )
    except Exception as exc:
        logger.warning(
            "[connection-registry] connection_secrets upsert failed id=%s: %s",
            connection_id,
            exc,
        )


def persist_connection_metadata(
    *,
    connection_id: str,
    connector: str,
    metadata: dict[str, Any],
    credentials: dict[str, Any],
) -> None:
    """Upsert connection metadata into control.connections when credentials are available."""
    creds = normalize_databricks_payload(dict(credentials))
    host = creds.get("server_hostname")
    http_path = creds.get("http_path")
    token = creds.get("access_token")
    catalog = str(metadata.get("catalog_name") or "").strip()
    if not host or not http_path or not token or not catalog:
        return

    client = DatabricksSqlClient(
        server_hostname=str(host),
        http_path=str(http_path),
        access_token=str(token),
    )
    doc = dict(metadata)
    doc.setdefault("id", connection_id)
    doc.setdefault("datasource", connector)
    fqn = quote_fqn(catalog, "control", "connections")
    row = {
        "id": connection_id,
        "datasource": connector,
        "connection_name": doc.get("connection_name"),
        "environment": doc.get("environment"),
        "region": doc.get("region"),
        "description": doc.get("description"),
        "owner_team": doc.get("owner_team"),
        "is_active": doc.get("is_active", True),
        "test_status": doc.get("test_status"),
        "test_error": doc.get("test_error"),
        "test_latency_ms": doc.get("test_latency_ms"),
        "scope_enabled": doc.get("scope_enabled", True),
        "allowed_databases": doc.get("allowed_databases") or [],
        "allowed_schemas": doc.get("allowed_schemas") or [],
        "allowed_tables": doc.get("allowed_tables") or [],
        "allowed_dashboards": doc.get("allowed_dashboards") or [],
        "storage_mode": doc.get("storage_mode"),
        "s3_root": doc.get("s3_root"),
        "catalog_name": catalog,
        "created_by": doc.get("created_by"),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "document_json": json.dumps(doc, separators=(",", ":")),
    }
    try:
        client.execute(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`control`")
        client.merge_row(fqn, "id", row)
    except Exception as exc:
        logger.warning(
            "[connection-registry] control.connections upsert failed id=%s: %s",
            connection_id,
            exc,
        )


def sync_connection_credentials_to_delta(
    *,
    connection_id: str,
    connector: str,
    credentials: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    catalog: str | None = None,
) -> None:
    """
    After catalog provisioning (or credential save), persist:
    - control.connection_secrets (+ Secret Scope upload)
    - control.connections metadata row
    """
    from app.providers.databricks.control_plane_store import registry_put_connection

    meta = dict(metadata or get_connection_metadata(connection_id, connector))
    catalog_name = str(catalog or meta.get("catalog_name") or "").strip()
    if not catalog_name:
        raise RuntimeError(f"Connection {connection_id} has no catalog_name for Delta sync")

    creds = normalize_databricks_payload(dict(credentials))
    host = creds.get("server_hostname")
    if host:
        meta["host"] = str(host).strip().removeprefix("https://").removeprefix("http://").strip("/")
    meta["catalog_name"] = catalog_name
    meta.setdefault("id", connection_id)
    meta.setdefault("datasource", connector)

    persist_connection_secret_ref(
        connection_id=connection_id,
        connector=connector,
        credentials=credentials,
        catalog=catalog_name,
    )
    persist_connection_metadata(
        connection_id=connection_id,
        connector=connector,
        metadata=meta,
        credentials=credentials,
    )
    registry_put_connection(meta)
    clear_discovery_cache()
    logger.info(
        "[connection-registry] synced connection id=%s to catalog=%s (connections + connection_secrets)",
        connection_id,
        catalog_name,
    )
