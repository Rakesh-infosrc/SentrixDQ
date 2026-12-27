"""Connection-scoped Unity Catalog control plane persistence.

Local bootstrap (always on disk):
- ``databricks_connections.json`` — minimal connection registry (id, catalog_name, test status, …)
- ``databricks_credentials.json.enc`` — encrypted workspace credentials for startup

Authoritative in Delta (per-connection catalog):
- ``control.connection_scopes`` — scoped catalogs / schemas / tables / dashboards
- ``config.table_configs``, ``config.rules``, ``config.schedules``, …

Optional dev mirror when ``DATABRICKS_JSON_BOOTSTRAP=true``:
- ``databricks_table_configs.json``
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.providers.databricks.ddl import TABLE_SPECS
from app.providers.databricks.sql_client import DatabricksSqlClient, quote_fqn, quote_identifier
from app.services.integrations.base import load_credentials, save_credentials

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).resolve().parents[3] / "data"
CONNECTIONS_BOOTSTRAP_PATH = _DATA_DIR / "databricks_connections.json"
CONFIGS_BOOTSTRAP_PATH = _DATA_DIR / "databricks_table_configs.json"
CREDENTIALS_BOOTSTRAP_PATH = _DATA_DIR / "databricks_credentials.json.enc"

_CONTROL_TABLES = frozenset({
    "connections",
    "connection_secrets",
    "connection_scopes",
    "granted_scopes",
})
_CONFIG_TABLES = frozenset({"table_configs", "rules", "rule_parameters", "schedules"})

_SCOPE_FIELDS = frozenset({
    "scope_enabled",
    "allowed_databases",
    "allowed_schemas",
    "allowed_tables",
    "allowed_dashboards",
})

_SCHEMA_ENSURED: set[tuple[str, str]] = set()
_CONNECTION_CP_ENSURED: set[str] = set()
_CONN_CACHE_LOCK = threading.RLock()
_ALL_CONNS_CACHE: dict[str, dict[str, Any]] | None = None
_ALL_CONNS_CACHE_TS: float = 0.0
_CONN_CACHE_TTL_SEC = 120.0


def _load_all_connections_delta_cached(*, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    global _ALL_CONNS_CACHE, _ALL_CONNS_CACHE_TS
    now = time.monotonic()
    with _CONN_CACHE_LOCK:
        if not force_refresh and _ALL_CONNS_CACHE is not None and (now - _ALL_CONNS_CACHE_TS) < _CONN_CACHE_TTL_SEC:
            return _ALL_CONNS_CACHE
        catalog = platform_catalog()
        client = platform_sql_client()
        if not catalog or not client:
            return _ALL_CONNS_CACHE or {}
        try:
            ensure_control_config_schema(catalog, client)
            docs = fetch_all_documents(client, catalog, "control", "connections")
            rebuilt: dict[str, dict[str, Any]] = {}
            for doc in docs:
                cid = str(doc.get("id") or "")
                if cid:
                    rebuilt[cid] = registry_connection_doc(doc)
            _ALL_CONNS_CACHE = rebuilt
            _ALL_CONNS_CACHE_TS = time.monotonic()
            return rebuilt
        except Exception as exc:
            logger.warning("[control-plane] list all connections delta: %s", exc)
            return _ALL_CONNS_CACHE or {}


def _cache_put_connection(doc: dict[str, Any]) -> None:
    global _ALL_CONNS_CACHE, _ALL_CONNS_CACHE_TS
    cid = str(doc.get("id") or "")
    if not cid:
        return
    with _CONN_CACHE_LOCK:
        if _ALL_CONNS_CACHE is None:
            _ALL_CONNS_CACHE = {}
        _ALL_CONNS_CACHE[cid] = registry_connection_doc(doc)
        _ALL_CONNS_CACHE_TS = time.monotonic()


def _cache_delete_connection(connection_id: str) -> None:
    with _CONN_CACHE_LOCK:
        if _ALL_CONNS_CACHE is not None:
            _ALL_CONNS_CACHE.pop(connection_id, None)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_bootstrap_enabled() -> bool:
    return os.getenv("DATABRICKS_JSON_BOOTSTRAP", "true").lower() not in {"0", "false", "no"}


def delta_only_mode() -> bool:
    """When true, connection registry and credentials must not use local JSON files."""
    return not json_bootstrap_enabled()


def platform_catalog() -> str | None:
    from app.core.databricks_config import get_databricks_settings

    catalog = str(get_databricks_settings().default_catalog or "").strip()
    return catalog or None


def platform_sql_client() -> DatabricksSqlClient | None:
    """Warehouse client for platform-catalog reads (workspace identity or workspace-native)."""
    try:
        from app.services.databricks.workspace_identity import (
            WORKSPACE_CONNECTION_ID,
            is_workspace_identity_active,
            resolve_sql_credentials,
        )

        if is_workspace_identity_active():
            creds = resolve_sql_credentials(prefer_user=False)
            return DatabricksSqlClient(
                server_hostname=str(creds["server_hostname"]),
                http_path=str(creds["http_path"]),
                access_token=str(creds["access_token"]),
            )
        return sql_client_for_connection(WORKSPACE_CONNECTION_ID)
    except Exception as exc:
        logger.debug("[control-plane] platform sql client unavailable: %s", exc)
        return None


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Bootstrap JSON (dev fallback only)
# ---------------------------------------------------------------------------


def bootstrap_list_connections(datasource: str | None = None) -> list[dict[str, Any]]:
    if delta_only_mode():
        if datasource:
            return list_connections_delta(datasource)
        merged: dict[str, dict[str, Any]] = {}
        for ds in ("databricks", "snowflake", "bigquery"):
            for doc in list_connections_delta(ds):
                cid = str(doc.get("id") or "")
                if cid:
                    merged[cid] = doc
        return list(merged.values())
    if not CONNECTIONS_BOOTSTRAP_PATH.exists():
        return []
    try:
        data = json.loads(CONNECTIONS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
        docs = list(data.get("connections") or [])
    except Exception:
        return []
    if datasource:
        docs = [d for d in docs if str(d.get("datasource", "")).lower() == datasource.lower()]
    return [d for d in docs if isinstance(d, dict)]


def bootstrap_get_connection(connection_id: str) -> dict[str, Any] | None:
    if delta_only_mode():
        cached_map = _load_all_connections_delta_cached()
        if connection_id in cached_map:
            return dict(cached_map[connection_id])
        catalog = platform_catalog()
        client = platform_sql_client()
        if catalog and client:
            try:
                ensure_control_config_schema(catalog, client)
                doc = fetch_one_document(client, catalog, "control", "connections", "id", connection_id)
                if doc:
                    _cache_put_connection(doc)
                    return dict(doc)
            except Exception as exc:
                logger.debug("[control-plane] delta get connection id=%s: %s", connection_id, exc)
        return None
    for doc in bootstrap_list_connections():
        if doc.get("id") == connection_id:
            return dict(doc)
    return None


def registry_connection_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Strip Delta-owned scope fields before persisting the local connection registry."""
    return {k: v for k, v in doc.items() if k not in _SCOPE_FIELDS}


def legacy_scope_from_doc(doc: dict[str, Any]) -> dict[str, Any] | None:
    """Return scope payload if legacy JSON still embeds scope arrays."""
    if not any(doc.get(k) for k in _SCOPE_FIELDS if k != "scope_enabled"):
        if doc.get("scope_enabled") is None:
            return None
    return {
        "scope_enabled": doc.get("scope_enabled", True),
        "allowed_databases": list(doc.get("allowed_databases") or []),
        "allowed_schemas": list(doc.get("allowed_schemas") or []),
        "allowed_tables": list(doc.get("allowed_tables") or []),
        "allowed_dashboards": list(doc.get("allowed_dashboards") or []),
    }


def registry_put_connection(doc: dict[str, Any]) -> None:
    """Persist minimal connection registry. JSON mirror only when bootstrap enabled."""
    slim = registry_connection_doc(doc)
    if delta_only_mode():
        write_connection_delta_platform(slim)
        return
    data: dict[str, Any] = {"connections": []}
    if CONNECTIONS_BOOTSTRAP_PATH.exists():
        try:
            data = json.loads(CONNECTIONS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    docs = [d for d in list(data.get("connections") or []) if d.get("id") != slim.get("id")]
    docs.append(slim)
    data["connections"] = docs
    CONNECTIONS_BOOTSTRAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONNECTIONS_BOOTSTRAP_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def bootstrap_put_connection(doc: dict[str, Any]) -> None:
    registry_put_connection(doc)


def bootstrap_delete_connection(connection_id: str, datasource: str) -> bool:
    if delta_only_mode():
        _cache_delete_connection(connection_id)
        catalog = platform_catalog()
        client = platform_sql_client()
        if catalog and client:
            try:
                delete_row(client, catalog, "control", "connections", "id", connection_id)
                return True
            except Exception as exc:
                logger.warning("[control-plane] delta delete connection id=%s: %s", connection_id, exc)
        return False
    if not CONNECTIONS_BOOTSTRAP_PATH.exists():
        return False
    data = json.loads(CONNECTIONS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
    docs = list(data.get("connections") or [])
    kept = [d for d in docs if not (d.get("id") == connection_id and d.get("datasource") == datasource)]
    data["connections"] = kept
    CONNECTIONS_BOOTSTRAP_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(kept) != len(docs)


def bootstrap_list_table_configs(datasource: str | None = None) -> list[dict[str, Any]]:
    if not CONFIGS_BOOTSTRAP_PATH.exists():
        return []
    try:
        data = json.loads(CONFIGS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
        docs = list(data.get("table_configs") or [])
    except Exception:
        return []
    if datasource:
        docs = [d for d in docs if str(d.get("datasource", "")).lower() == datasource.lower()]
    return [d for d in docs if isinstance(d, dict)]


def bootstrap_put_table_config(doc: dict[str, Any]) -> None:
    registry_put_table_config(doc)


def registry_put_table_config(doc: dict[str, Any]) -> None:
    """Optional dev mirror of table configs when ``DATABRICKS_JSON_BOOTSTRAP`` is enabled."""
    if not json_bootstrap_enabled():
        return
    data: dict[str, Any] = {"table_configs": []}
    if CONFIGS_BOOTSTRAP_PATH.exists():
        try:
            data = json.loads(CONFIGS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    docs = [d for d in list(data.get("table_configs") or []) if d.get("doc_id") != doc.get("doc_id")]
    docs.append(doc)
    data["table_configs"] = docs
    CONFIGS_BOOTSTRAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIGS_BOOTSTRAP_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def bootstrap_delete_table_config(doc_id: str) -> None:
    if not CONFIGS_BOOTSTRAP_PATH.exists():
        return
    data = json.loads(CONFIGS_BOOTSTRAP_PATH.read_text(encoding="utf-8"))
    data["table_configs"] = [d for d in list(data.get("table_configs") or []) if d.get("doc_id") != doc_id]
    CONFIGS_BOOTSTRAP_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def bootstrap_load_credentials(connector: str, connection_id: str) -> dict[str, Any] | None:
    from app.services.platform.native_mode import local_secrets_allowed

    if not local_secrets_allowed():
        return None
    key = f"{connector}:{connection_id}"
    raw = load_credentials(key, path=CREDENTIALS_BOOTSTRAP_PATH)
    return dict(raw) if raw else None


def bootstrap_save_credentials(connector: str, connection_id: str, payload: dict[str, Any]) -> None:
    """Encrypted local cache — skipped in native production (Secret Scope / OBO only)."""
    from app.services.platform.native_mode import local_secrets_allowed

    if not local_secrets_allowed():
        return

    save_credentials(f"{connector}:{connection_id}", payload, path=CREDENTIALS_BOOTSTRAP_PATH)


def bootstrap_delete_credentials(connector: str, connection_id: str) -> None:
    from app.services.integrations.base import _read_encrypted_file, _write_encrypted_file

    key = f"{connector}:{connection_id}"
    data = _read_encrypted_file(CREDENTIALS_BOOTSTRAP_PATH)
    if key in data:
        data.pop(key, None)
        _write_encrypted_file(CREDENTIALS_BOOTSTRAP_PATH, data)


# ---------------------------------------------------------------------------
# SQL client + schema
# ---------------------------------------------------------------------------


def sql_client_for_connection(connection_id: str, connector: str = "databricks") -> DatabricksSqlClient | None:
    """Build warehouse client from encrypted cache, Secret Scope, or Delta connection_secrets."""
    try:
        from app.providers.databricks.connection_registry import sql_client_for_connection as registry_client

        return registry_client(connection_id, connector)
    except Exception as exc:
        logger.debug("[control-plane] sql client via registry id=%s: %s", connection_id, exc)
        return None


def catalog_for_connection(connection_id: str, connector: str = "databricks") -> str | None:
    """Resolve catalog_name from the application connection registry only."""
    doc = bootstrap_get_connection(connection_id)
    if not doc:
        return None
    catalog = str(doc.get("catalog_name") or "").strip()
    return catalog or None


def mark_control_config_schema_ensured(catalog: str) -> None:
    """Skip redundant DDL during credential sync right after product provisioning."""
    _SCHEMA_ENSURED.add((catalog, "control_config"))


def ensure_control_config_schema(catalog: str, client: DatabricksSqlClient) -> None:
    key = (catalog, "control_config")
    if key in _SCHEMA_ENSURED:
        return
    from app.providers.databricks.ddl import create_catalog_statement

    try:
        client.execute(create_catalog_statement(catalog))
    except Exception:
        pass
    for schema in ("control", "config"):
        client.execute(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`{schema}`")
    for spec in TABLE_SPECS:
        if spec.schema in ("control", "config") and (
            spec.name in _CONTROL_TABLES or spec.name in _CONFIG_TABLES
        ):
            client.execute(spec.create_statement(catalog))
    _SCHEMA_ENSURED.add(key)


def merge_row(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    table: str,
    key_column: str,
    row: dict[str, Any],
) -> None:
    ensure_control_config_schema(catalog, client)
    fqn = quote_fqn(catalog, schema, table)
    client.merge_row(fqn, key_column, row)


def fetch_one_document(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    table: str,
    key_column: str,
    key_value: str,
    *,
    extra_where: tuple[str, tuple[Any, ...]] | None = None,
) -> dict[str, Any] | None:
    fqn = quote_fqn(catalog, schema, table)
    where = f"{quote_identifier(key_column)} = ?"
    params: list[Any] = [key_value]
    if extra_where:
        where += f" AND {extra_where[0]}"
        params.extend(list(extra_where[1]))
    row = client.fetch_one(
        f"SELECT {quote_identifier('document_json')} FROM {fqn} WHERE {where} LIMIT 1",
        tuple(params),
    )
    if not row:
        return None
    return _loads(row.get("document_json"))


def fetch_all_documents(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    table: str,
    *,
    where_sql: str = "",
    params: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    fqn = quote_fqn(catalog, schema, table)
    suffix = f" WHERE {where_sql}" if where_sql else ""
    rows = client.fetch_all(
        f"SELECT {quote_identifier('document_json')} FROM {fqn}{suffix}",
        params,
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        doc = _loads(row.get("document_json"))
        if doc:
            out.append(doc)
    return out


def delete_row(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    table: str,
    key_column: str,
    key_value: str,
    *,
    extra_where: tuple[str, tuple[Any, ...]] | None = None,
) -> None:
    fqn = quote_fqn(catalog, schema, table)
    where = f"{quote_identifier(key_column)} = ?"
    params: list[Any] = [key_value]
    if extra_where:
        where += f" AND {extra_where[0]}"
        params.extend(list(extra_where[1]))
    client.execute(f"DELETE FROM {fqn} WHERE {where}", tuple(params))


def delete_rule_rows(
    connection_id: str,
    table_name: str,
    rule_ids: list[str],
) -> None:
    """Targeted delete of config.rules rows (Phase 2 partial sync)."""
    if not rule_ids:
        return
    cat = catalog_for_connection(connection_id)
    if not cat:
        return
    client = sql_client_for_connection(connection_id)
    if not client:
        return
    for rule_id in rule_ids:
        try:
            delete_row(
                client,
                cat,
                "config",
                "rules",
                "rule_id",
                rule_id,
                extra_where=(
                    f"{quote_identifier('connection_id')} = ? AND {quote_identifier('table_name')} = ?",
                    (connection_id, table_name),
                ),
            )
        except Exception as exc:
            logger.warning("[control-plane] delete rule %s: %s", rule_id, exc)


# ---------------------------------------------------------------------------
# Connection registry (databricks_connections.json)
# ---------------------------------------------------------------------------


def iter_connection_catalogs(datasource: str | None = "databricks") -> list[tuple[str, str]]:
    """Return (connection_id, catalog_name) pairs from the connection registry."""
    pairs: list[tuple[str, str]] = []
    for doc in bootstrap_list_connections(datasource):
        cid = str(doc.get("id") or "")
        cat = str(doc.get("catalog_name") or "").strip()
        if cid and cat:
            pairs.append((cid, cat))
    return pairs


def clear_discovery_cache() -> None:
    """No-op — registry is file-based; kept for call-site compatibility."""
    return None


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------


def connection_row_from_doc(doc: dict[str, Any], *, scope: dict[str, Any] | None = None) -> dict[str, Any]:
    full = dict(doc)
    if scope:
        full.update(scope)
    full.setdefault("updated_at", utc_now_iso())
    return {
        "id": full.get("id"),
        "datasource": full.get("datasource"),
        "connection_name": full.get("connection_name"),
        "environment": full.get("environment"),
        "region": full.get("region"),
        "description": full.get("description"),
        "owner_team": full.get("owner_team"),
        "is_active": full.get("is_active", False),
        "test_status": full.get("test_status"),
        "test_error": full.get("test_error"),
        "test_latency_ms": full.get("test_latency_ms"),
        "scope_enabled": full.get("scope_enabled", True),
        "allowed_databases": full.get("allowed_databases") or [],
        "allowed_schemas": full.get("allowed_schemas") or [],
        "allowed_tables": full.get("allowed_tables") or [],
        "allowed_dashboards": full.get("allowed_dashboards") or [],
        "storage_mode": full.get("storage_mode"),
        "s3_root": full.get("s3_root"),
        "catalog_name": full.get("catalog_name"),
        "created_by": full.get("created_by"),
        "created_at": full.get("created_at"),
        "updated_at": full.get("updated_at"),
        "document_json": _dumps(full),
    }


def read_connection_delta(connection_id: str, catalog: str) -> dict[str, Any] | None:
    """Read control.connections row using local credentials (avoids resolve recursion)."""
    from app.services.integrations.databricks import normalize_databricks_payload

    bootstrap = normalize_databricks_payload(
        dict(bootstrap_load_credentials("databricks", connection_id) or {})
    )
    if not bootstrap.get("server_hostname") or not bootstrap.get("access_token"):
        return None
    client = DatabricksSqlClient(
        server_hostname=str(bootstrap["server_hostname"]),
        http_path=str(bootstrap.get("http_path") or ""),
        access_token=str(bootstrap["access_token"]),
    )
    try:
        return fetch_one_document(client, catalog, "control", "connections", "id", connection_id)
    except Exception as exc:
        logger.debug("[control-plane] read connection delta id=%s: %s", connection_id, exc)
        return None


def write_connection_delta_platform(doc: dict[str, Any]) -> bool:
    """Write connection metadata to the platform control catalog (Delta-only registry)."""
    connection_id = str(doc.get("id") or "")
    catalog = platform_catalog() or str(doc.get("catalog_name") or "")
    if not connection_id or not catalog:
        return False
    _cache_put_connection(doc)
    client = platform_sql_client()
    if not client:
        return False
    try:
        ensure_control_config_schema(catalog, client)
        merge_row(
            client,
            catalog,
            "control",
            "connections",
            "id",
            connection_row_from_doc(doc),
        )
        clear_discovery_cache()
        return True
    except Exception as exc:
        logger.warning("[control-plane] write platform connection id=%s: %s", connection_id, exc)
        return False


def write_connection_delta(doc: dict[str, Any]) -> bool:
    connection_id = str(doc.get("id") or "")
    catalog = str(doc.get("catalog_name") or "")
    if not connection_id or not catalog:
        return False
    if catalog == (platform_catalog() or ""):
        return True
    if str(doc.get("catalog_scan_status") or "") != "provisioned":
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    scope: dict[str, Any] | None = None
    try:
        scope = read_scope_delta(connection_id, catalog)
    except Exception:
        pass
    try:
        merge_row(
            client,
            catalog,
            "control",
            "connections",
            "id",
            connection_row_from_doc(doc, scope=scope),
        )
        clear_discovery_cache()
        return True
    except Exception as exc:
        logger.warning("[control-plane] write connection delta id=%s: %s", connection_id, exc)
        return False


def list_connections_delta(datasource: str) -> list[dict[str, Any]]:
    """List connections from Unity Catalog Delta (platform catalog)."""
    if not delta_only_mode():
        return bootstrap_list_connections(datasource)

    all_docs = _load_all_connections_delta_cached()
    matched = [
        dict(d)
        for d in all_docs.values()
        if str(d.get("datasource") or "").lower() == datasource.lower()
    ]
    if matched:
        return matched

    if datasource == "databricks":
        try:
            from app.services.databricks.workspace_connection_service import ensure_workspace_connection

            doc = ensure_workspace_connection(datasource=datasource)
            if doc:
                slim = registry_connection_doc(doc)
                _cache_put_connection(slim)
                return [slim]
        except Exception as exc:
            logger.debug("[control-plane] workspace connection fallback: %s", exc)
    return []


# ---------------------------------------------------------------------------
# Connection scopes (control.connection_scopes)
# ---------------------------------------------------------------------------


def scope_row(connection_id: str, scope: dict[str, Any]) -> dict[str, Any]:
    doc = {"connection_id": connection_id, **scope, "updated_at": utc_now_iso()}
    return {
        "connection_id": connection_id,
        "scope_enabled": scope.get("scope_enabled", True),
        "allowed_databases": scope.get("allowed_databases") or [],
        "allowed_schemas": scope.get("allowed_schemas") or [],
        "allowed_tables": scope.get("allowed_tables") or [],
        "allowed_dashboards": scope.get("allowed_dashboards") or [],
        "updated_at": doc["updated_at"],
        "document_json": _dumps(doc),
    }


def clear_scope_read_cache(connection_id: str | None = None) -> None:
    """Invalidate cached connection scope reads (all connections if id omitted)."""
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache = get_metadata_cache_service()
    if connection_id:
        cache.invalidate(keys.scope(connection_id))
    else:
        cache.invalidate_prefix("scope:")


def ensure_connection_control_plane(connection_id: str) -> bool:
    """Create DQ catalog + control/config schemas when missing (e.g. after partial provision)."""
    if connection_id in _CONNECTION_CP_ENSURED:
        return True
    catalog = catalog_for_connection(connection_id)
    if not catalog:
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    doc = bootstrap_get_connection(connection_id) or {}
    managed_location = str(doc.get("s3_root") or "").strip() or None
    try:
        from app.providers.databricks.ddl import create_catalog_statement, mark_catalog_ddl_ensured

        client.execute(create_catalog_statement(catalog, managed_location))
    except Exception as exc:
        logger.debug("[control-plane] ensure catalog id=%s: %s", connection_id, exc)
    try:
        ensure_control_config_schema(catalog, client)
        mark_catalog_ddl_ensured(catalog)
        _CONNECTION_CP_ENSURED.add(connection_id)
        return True
    except Exception as exc:
        logger.warning("[control-plane] ensure control/config id=%s: %s", connection_id, exc)
        return False


def read_scope_delta(connection_id: str, catalog: str) -> dict[str, Any] | None:
    from app.services.cache.metadata import get_metadata_cache_service, keys

    cache_key = keys.scope(connection_id)
    return get_metadata_cache_service().get_or_load(
        cache_key,
        namespace="scope",
        loader=lambda: _read_scope_delta_uncached(connection_id, catalog),
    )


def _read_scope_delta_uncached(connection_id: str, catalog: str) -> dict[str, Any] | None:
    client = sql_client_for_connection(connection_id)
    if not client:
        return None
    doc: dict[str, Any] | None = None
    try:
        doc = fetch_one_document(
            client, catalog, "control", "connection_scopes", "connection_id", connection_id
        )
        if doc:
            return doc
    except Exception:
        pass
    try:
        fqn = quote_fqn(catalog, "control", "connection_scopes")
        row = client.fetch_one(
            f"""
            SELECT {quote_identifier('scope_enabled')},
                   {quote_identifier('allowed_databases')},
                   {quote_identifier('allowed_schemas')},
                   {quote_identifier('allowed_tables')},
                   {quote_identifier('allowed_dashboards')}
            FROM {fqn}
            WHERE {quote_identifier('connection_id')} = ?
            LIMIT 1
            """,
            (connection_id,),
        )
        if row:
            doc = {
                "connection_id": connection_id,
                "scope_enabled": row.get("scope_enabled", True),
                "allowed_databases": list(row.get("allowed_databases") or []),
                "allowed_schemas": list(row.get("allowed_schemas") or []),
                "allowed_tables": list(row.get("allowed_tables") or []),
                "allowed_dashboards": list(row.get("allowed_dashboards") or []),
            }
    except Exception as exc:
        logger.debug("[control-plane] read scope delta id=%s: %s", connection_id, exc)
        doc = None

    return doc


def write_scope_delta(connection_id: str, catalog: str, scope: dict[str, Any]) -> bool:
    clear_scope_read_cache(connection_id)
    if not ensure_connection_control_plane(connection_id):
        logger.warning("[control-plane] control plane unavailable for scope id=%s", connection_id)
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    try:
        merge_row(
            client,
            catalog,
            "control",
            "connection_scopes",
            "connection_id",
            scope_row(connection_id, scope),
        )
        return True
    except Exception as exc:
        logger.warning("[control-plane] write scope id=%s: %s", connection_id, exc)
        return False


# ---------------------------------------------------------------------------
# Table configs + rules
# ---------------------------------------------------------------------------


def table_config_row(doc: dict[str, Any]) -> dict[str, Any]:
    cfg = doc.get("config_json") or {}
    if isinstance(cfg, str):
        cfg = _loads(cfg)
    return {
        "doc_id": doc.get("doc_id"),
        "connection_id": cfg.get("connection_id") or doc.get("connection_id"),
        "datasource": doc.get("datasource"),
        "table_name": doc.get("table_name"),
        "version": doc.get("version"),
        "updated_at": doc.get("updated_at"),
        "updated_by": doc.get("updated_by"),
        "config_json": _dumps(cfg) if isinstance(cfg, dict) else str(cfg),
        "document_json": _dumps(doc),
    }


def write_table_config_delta(
    connection_id: str,
    doc: dict[str, Any],
    *,
    rule_ids_to_sync: list[str] | None = None,
) -> bool:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    try:
        merge_row(client, cat, "config", "table_configs", "doc_id", table_config_row(doc))
        _sync_rules_delta(client, cat, connection_id, doc, rule_ids_to_sync=rule_ids_to_sync)
        return True
    except Exception as exc:
        logger.warning("[control-plane] write table_config: %s", exc)
        return False


def _rule_rows(connection_id: str, doc: dict[str, Any]) -> list[dict[str, Any]]:
    cfg = doc.get("config_json") or {}
    if isinstance(cfg, str):
        cfg = _loads(cfg)
    datasource = str(doc.get("datasource") or cfg.get("datasource") or "")
    table_name = str(doc.get("table_name") or cfg.get("table_name") or "")
    rules = cfg.get("rules") or []
    rows: list[dict[str, Any]] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        rule_id = str(rule.get("rule_id") or "")
        if not rule_id:
            continue
        payload = dict(rule)
        payload.update({
            "connection_id": connection_id,
            "datasource": datasource,
            "table_name": table_name,
        })
        rows.append({
            "rule_id": rule_id,
            "connection_id": connection_id,
            "datasource": datasource,
            "table_name": table_name,
            "lifecycle_status": rule.get("lifecycle_status", "ACTIVE"),
            "enabled": rule.get("enabled", True),
            "updated_at": doc.get("updated_at"),
            "document_json": _dumps(payload),
        })
    return rows


def _sync_rules_delta(
    client: DatabricksSqlClient,
    catalog: str,
    connection_id: str,
    doc: dict[str, Any],
    *,
    rule_ids_to_sync: list[str] | None = None,
) -> None:
    table_name = str(doc.get("table_name") or "")
    rows = _rule_rows(connection_id, doc)
    if rule_ids_to_sync:
        allow = {str(rid) for rid in rule_ids_to_sync}
        rows = [row for row in rows if str(row.get("rule_id") or "") in allow]
    else:
        from app.core.config import get_settings

        if not getattr(get_settings(), "dq_partial_rule_sync", True):
            delete_sql = (
                f"DELETE FROM {quote_fqn(catalog, 'config', 'rules')} "
                f"WHERE {quote_identifier('connection_id')} = ? "
                f"AND {quote_identifier('table_name')} = ?"
            )
            try:
                client.execute(delete_sql, (connection_id, table_name))
            except Exception:
                pass
    for row in rows:
        merge_row(client, catalog, "config", "rules", "rule_id", row)


def read_table_config_delta(connection_id: str, doc_id: str) -> dict[str, Any] | None:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return None
    client = sql_client_for_connection(connection_id)
    if not client:
        return None
    try:
        return fetch_one_document(client, cat, "config", "table_configs", "doc_id", doc_id)
    except Exception:
        return None


def list_table_configs_delta(connection_id: str, datasource: str | None = None) -> list[dict[str, Any]]:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return []
    client = sql_client_for_connection(connection_id)
    if not client:
        return []
    where = f"{quote_identifier('connection_id')} = ?"
    params: tuple[Any, ...] = (connection_id,)
    if datasource:
        where += f" AND {quote_identifier('datasource')} = ?"
        params = (connection_id, datasource)
    try:
        return fetch_all_documents(client, cat, "config", "table_configs", where_sql=where, params=params)
    except Exception:
        return []


def delete_table_config_delta(connection_id: str, doc_id: str) -> bool:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    try:
        delete_row(client, cat, "config", "table_configs", "doc_id", doc_id)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


def schedule_doc_id(datasource: str, table_name: str, connection_id: str | None = None) -> str:
    base = f"{datasource.replace('/', '--')}__{table_name.replace('/', '--')}"
    return f"{connection_id}::{base}" if connection_id else base


def schedule_row(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "doc_id": doc.get("doc_id"),
        "connection_id": doc.get("connection_id"),
        "datasource": doc.get("datasource"),
        "table_name": doc.get("table_name"),
        "enabled": doc.get("enabled", True),
        "frequency": doc.get("frequency"),
        "cron_expression": doc.get("cron_expression"),
        "updated_at": doc.get("updated_at"),
        "document_json": _dumps(doc),
    }


def write_schedule_delta(connection_id: str, doc: dict[str, Any]) -> bool:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    try:
        merge_row(client, cat, "config", "schedules", "doc_id", schedule_row(doc))
        return True
    except Exception as exc:
        logger.warning("[control-plane] write schedule: %s", exc)
        return False


def read_schedule_delta(connection_id: str, doc_id: str) -> dict[str, Any] | None:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return None
    client = sql_client_for_connection(connection_id)
    if not client:
        return None
    try:
        return fetch_one_document(client, cat, "config", "schedules", "doc_id", doc_id)
    except Exception:
        return None


def list_schedules_delta(connection_id: str | None = None, datasource: str | None = "databricks") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    pairs = iter_connection_catalogs(datasource)
    if connection_id:
        cat = catalog_for_connection(connection_id)
        pairs = [(connection_id, cat)] if cat else []
    for cid, cat in pairs:
        if not cat:
            continue
        client = sql_client_for_connection(cid)
        if not client:
            continue
        try:
            docs = fetch_all_documents(client, cat, "config", "schedules")
            if connection_id:
                docs = [d for d in docs if str(d.get("connection_id") or cid) == connection_id]
            out.extend(docs)
        except Exception:
            continue
    return out


def delete_schedule_delta(connection_id: str, doc_id: str) -> bool:
    cat = catalog_for_connection(connection_id)
    if not cat:
        return False
    client = sql_client_for_connection(connection_id)
    if not client:
        return False
    try:
        delete_row(client, cat, "config", "schedules", "doc_id", doc_id)
        return True
    except Exception:
        return False
