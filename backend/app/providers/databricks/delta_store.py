"""Shared Delta table helpers for Databricks provider repositories."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Iterable

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.sql_client import DatabricksSqlClient, quote_fqn, quote_identifier


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


def dumps_json(value: Any) -> str:
    return json.dumps(value, default=json_default, ensure_ascii=False, separators=(",", ":"))


def loads_json(value: Any) -> dict[str, Any]:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(str(value))
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _catalog() -> str:
    settings = get_databricks_settings()
    catalog = settings.default_catalog
    if not catalog:
        raise RuntimeError("DATABRICKS_DQ_CATALOG is required for Databricks persistence.")
    return catalog


class DatabricksDeltaStore:
    """Small repository helper for document-shaped Delta tables."""

    def __init__(
        self,
        schema: str,
        table: str,
        *,
        key_column: str = "doc_id",
        catalog: str | None = None,
        client: DatabricksSqlClient | None = None,
    ) -> None:
        self.catalog = catalog or _catalog()
        self.schema = schema
        self.table = table
        self.key_column = key_column
        if client is not None:
            self.client = client
        else:
            sp_client = None
            try:
                from app.services.databricks.workspace_identity import (
                    is_workspace_identity_active,
                    resolve_sql_credentials,
                )

                if is_workspace_identity_active():
                    creds = resolve_sql_credentials(prefer_user=False)
                    sp_client = DatabricksSqlClient(
                        server_hostname=str(creds["server_hostname"]),
                        http_path=str(creds["http_path"]),
                        access_token=str(creds["access_token"]),
                        token_provider=lambda: str(
                            resolve_sql_credentials(prefer_user=False).get("access_token") or ""
                        ),
                    )
            except Exception:
                sp_client = None
            self.client = sp_client or DatabricksSqlClient()

    def _ensure(self) -> None:
        from app.providers.databricks.ddl import ensure_table

        ensure_table(self.client, self.catalog, self.schema, self.table)

    @property
    def fqn(self) -> str:
        return quote_fqn(self.catalog, self.schema, self.table)

    def _document_column(self) -> str:
        return "document_json"

    def get(self, doc_id: str) -> dict[str, Any] | None:
        self._ensure()
        row = self.client.fetch_one(
            f"SELECT {quote_identifier(self._document_column())} FROM {self.fqn} "
            f"WHERE {quote_identifier(self.key_column)} = ? LIMIT 1",
            (doc_id,),
        )
        if not row:
            return None
        return loads_json(row.get(self._document_column()))

    def upsert(
        self,
        doc_id: str,
        document: dict[str, Any],
        *,
        typed_values: dict[str, Any] | None = None,
    ) -> None:
        self._ensure()
        values = dict(typed_values or {})
        values[self.key_column] = doc_id
        values[self._document_column()] = dumps_json(document)
        self.client.merge_row(self.fqn, self.key_column, values)

    def delete(self, doc_id: str) -> bool:
        self._ensure()
        existed = self.get(doc_id) is not None
        self.client.execute(
            f"DELETE FROM {self.fqn} WHERE {quote_identifier(self.key_column)} = ?",
            (doc_id,),
        )
        return existed

    def list(
        self,
        *,
        filters: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure()
        where: list[str] = []
        params: list[Any] = []
        for col, value in (filters or {}).items():
            if value is None:
                continue
            where.append(f"{quote_identifier(col)} = ?")
            params.append(value)
        where_sql = " WHERE " + " AND ".join(where) if where else ""
        limit_sql = f" LIMIT {max(1, int(limit))}" if limit else ""
        rows = self.client.fetch_all(
            f"SELECT {quote_identifier(self._document_column())} FROM {self.fqn}{where_sql}{limit_sql}",
            tuple(params),
        )
        return [loads_json(row.get(self._document_column())) for row in rows]

    def stream(self) -> list[tuple[str, dict[str, Any]]]:
        self._ensure()
        rows = self.client.fetch_all(
            f"SELECT {quote_identifier(self.key_column)}, {quote_identifier(self._document_column())} "
            f"FROM {self.fqn}"
        )
        out: list[tuple[str, dict[str, Any]]] = []
        for row in rows:
            doc_id = str(row.get(self.key_column) or "")
            if doc_id and not doc_id.startswith("_"):
                out.append((doc_id, loads_json(row.get(self._document_column()))))
        return out

    def query_prefix(
        self,
        field: str,
        prefix: str,
        *,
        limit: int = 10,
    ) -> list[tuple[str, dict[str, Any]]]:
        self._ensure()
        rows = self.client.fetch_all(
            f"SELECT {quote_identifier(self.key_column)}, {quote_identifier(self._document_column())} "
            f"FROM {self.fqn} WHERE {quote_identifier(field)} >= ? LIMIT {max(1, int(limit))}",
            (prefix,),
        )
        return [
            (str(row.get(self.key_column) or ""), loads_json(row.get(self._document_column())))
            for row in rows
        ]

    def delete_all(self) -> int:
        rows = self.stream()
        self.client.execute(f"DELETE FROM {self.fqn}")
        return len(rows)


NAMESPACE_TABLES: dict[str, tuple[str, str, str]] = {
    "connections": ("control", "connections", "id"),
    "table_configs": ("config", "table_configs", "doc_id"),
    "schedules": ("config", "schedules", "doc_id"),
    "anomaly_rules": ("config", "anomaly_rules", "anomaly_rule_id"),
    "table_summaries": ("results", "table_summaries", "doc_id"),
    "rule_results": ("results", "rule_results", "doc_id"),
    "anomalies": ("results", "anomalies", "anomaly_id"),
    "anomaly_observations": ("results", "anomaly_observations", "observation_id"),
    "dashboard_lineage": ("snapshots", "widget_snapshots", "snapshot_id"),
    "dashboards": ("snapshots", "widget_snapshots", "snapshot_id"),
}


def store_for_namespace(namespace: str) -> DatabricksDeltaStore:
    schema, table, key = NAMESPACE_TABLES.get(
        namespace,
        ("config", "table_configs", "doc_id"),
    )
    return DatabricksDeltaStore(schema, table, key_column=key)


def store_for_connection(
    connection_id: str,
    schema: str,
    table: str,
    *,
    key_column: str = "doc_id",
    datasource: str = "databricks",
) -> DatabricksDeltaStore:
    """Return a Delta store scoped to the connection catalog and SQL warehouse."""
    from app.providers.databricks.connection_runtime import resolve_connection_runtime

    runtime = resolve_connection_runtime(connection_id, datasource)
    return DatabricksDeltaStore(
        schema,
        table,
        key_column=key_column,
        catalog=runtime.catalog_name,
        client=runtime.client,
    )


def namespace_typed_values(namespace: str, document: dict[str, Any]) -> dict[str, Any]:
    """Extract common typed columns for high-value query paths."""

    if namespace == "connections":
        return {
            "id": document.get("id"),
            "datasource": document.get("datasource"),
            "connection_name": document.get("connection_name"),
            "environment": document.get("environment"),
            "region": document.get("region"),
            "description": document.get("description"),
            "owner_team": document.get("owner_team"),
            "is_active": document.get("is_active"),
            "test_status": document.get("test_status"),
            "test_error": document.get("test_error"),
            "test_latency_ms": document.get("test_latency_ms"),
            "scope_enabled": document.get("scope_enabled"),
            "allowed_databases": document.get("allowed_databases") or [],
            "allowed_schemas": document.get("allowed_schemas") or [],
            "allowed_tables": document.get("allowed_tables") or [],
            "allowed_dashboards": document.get("allowed_dashboards") or [],
            "storage_mode": document.get("storage_mode"),
            "s3_root": document.get("s3_root"),
            "catalog_name": document.get("catalog_name"),
            "created_by": document.get("created_by"),
            "created_at": document.get("created_at"),
            "updated_at": document.get("updated_at"),
        }
    if namespace == "table_configs":
        cfg = document.get("config_json") or {}
        return {
            "doc_id": document.get("doc_id"),
            "connection_id": cfg.get("connection_id") or document.get("connection_id"),
            "datasource": document.get("datasource"),
            "table_name": document.get("table_name"),
            "version": document.get("version"),
            "updated_at": document.get("updated_at"),
            "updated_by": document.get("updated_by"),
            "config_json": dumps_json(cfg),
        }
    if namespace == "table_summaries":
        return {
            "doc_id": document.get("doc_id"),
            "connection_id": document.get("connection_id"),
            "datasource": document.get("datasource"),
            "table_name": document.get("table_name"),
            "latest_execution_id": document.get("latest_execution_id"),
            "latest_ts": document.get("latest_ts"),
            "latest_dq_score": document.get("latest_dq_score"),
            "fail_count_24h": document.get("fail_count_24h"),
            "anomaly_open_count": document.get("anomaly_open_count"),
            "updated_at": document.get("updated_at"),
        }
    if namespace == "rule_results":
        return {
            "result_id": document.get("result_id") or document.get("doc_id"),
            "doc_id": document.get("doc_id") or document.get("result_id"),
            "run_id": document.get("run_id") or document.get("execution_id"),
            "execution_id": document.get("execution_id"),
            "rule_id": document.get("rule_id"),
            "connection_id": document.get("connection_id"),
            "datasource": document.get("datasource"),
            "table_name": document.get("table_name"),
            "expectation": document.get("expectation"),
            "status": document.get("status"),
            "unexpected_count": document.get("unexpected_count"),
            "total_count": document.get("total_count"),
            "execution_ts": document.get("execution_ts"),
            "created_at": document.get("created_at"),
            "result_date": str(document.get("created_at") or document.get("execution_ts") or "")[:10] or None,
            "details_json": dumps_json(document.get("details_json") or {}),
        }
    if namespace == "schedules":
        return {
            "doc_id": document.get("doc_id"),
            "connection_id": document.get("connection_id"),
            "datasource": document.get("datasource"),
            "table_name": document.get("table_name"),
            "enabled": document.get("enabled"),
            "frequency": document.get("frequency"),
            "cron_expression": document.get("cron_expression"),
            "updated_at": document.get("updated_at"),
        }
    if namespace in {"dashboard_lineage", "dashboards"}:
        return {
            "snapshot_id": document.get("doc_id"),
            "widget": namespace,
            "env": document.get("env"),
            "user_id": document.get("user_id"),
            "connection_scope_key": document.get("connection_scope_key"),
            "table_fqn": document.get("table_fqn"),
            "updated_at": document.get("updated_at"),
            "expires_at": document.get("expires_at"),
            "snapshot_version": document.get("snapshot_version"),
            "payload_json": dumps_json(document.get("payload") or document),
        }
    return {}


def filter_documents(
    docs: Iterable[dict[str, Any]],
    **filters: Any,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for doc in docs:
        if all(value is None or doc.get(key) == value for key, value in filters.items()):
            out.append(doc)
    return out
