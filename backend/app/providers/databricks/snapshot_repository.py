"""Databricks Delta backed snapshot repository."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from app.platform.snapshot_freshness import is_snapshot_fresh_by_updated_at
from app.providers.databricks.snapshot_keys import (
    asset_drilldown_snapshot_document_id,
    column_lineage_snapshot_document_id,
    executive_snapshot_document_id,
    feed_failures_snapshot_document_id,
    governance_snapshot_document_id,
    kpi_snapshot_document_id,
    lineage_snapshot_document_id,
    priority_assets_snapshot_document_id,
    rule_trends_snapshot_document_id,
    upstream_health_snapshot_document_id,
)
from app.providers.databricks.delta_store import DatabricksDeltaStore, dumps_json

_DEFAULT_LINEAGE_TTL_SEC = 86400
_DEFAULT_DRILLDOWN_TTL_SEC = 3600
_DEFAULT_COLUMN_LINEAGE_TTL_SEC = 600
_DEFAULT_KPI_TTL_SEC = 90
_DEFAULT_PRIORITY_ASSETS_TTL_SEC = 120
_DEFAULT_RULE_TRENDS_TTL_SEC = 300
_DEFAULT_FEED_FAILURES_TTL_SEC = 90
_DEFAULT_EXECUTIVE_TTL_SEC = 300
_DEFAULT_GOVERNANCE_TTL_SEC = 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DatabricksSnapshotRepository:
    @property
    def default_lineage_ttl_sec(self) -> int:
        return _DEFAULT_LINEAGE_TTL_SEC

    @property
    def default_drilldown_ttl_sec(self) -> int:
        return _DEFAULT_DRILLDOWN_TTL_SEC

    @property
    def default_column_lineage_ttl_sec(self) -> int:
        return _DEFAULT_COLUMN_LINEAGE_TTL_SEC

    def is_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return is_snapshot_fresh_by_updated_at(data, ttl_sec=ttl_sec)

    def is_lineage_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_drilldown_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_column_lineage_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_upstream_health_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def _store(self, table: str) -> DatabricksDeltaStore:
        return DatabricksDeltaStore("snapshots", table, key_column="snapshot_id")

    def _widget_store(self, connection_id: str | None = None) -> DatabricksDeltaStore:
        if connection_id:
            from app.providers.databricks.delta_store import store_for_connection

            return store_for_connection(
                connection_id,
                "snapshots",
                "widget_snapshots",
                key_column="snapshot_id",
            )
        return self._store("widget_snapshots")

    def _read_widget(
        self,
        snapshot_id: str,
        expected_widget: str | None,
        *,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        doc = self._widget_store(connection_id).get(snapshot_id)
        if not doc:
            return None
        if expected_widget and doc.get("widget") != expected_widget:
            return None
        return doc

    def _write_widget(
        self,
        *,
        connection_id: str | None,
        snapshot_id: str,
        widget: str,
        env: str,
        payload: dict[str, Any],
        ttl_seconds: int,
        snapshot_version: int,
        extra: dict[str, Any] | None = None,
    ) -> str:
        updated = _now()
        expires = updated + timedelta(seconds=max(1, int(ttl_seconds)))
        doc = {
            "snapshot_id": snapshot_id,
            "doc_id": snapshot_id,
            "widget": widget,
            "env": env,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload": payload,
            **(extra or {}),
        }
        typed_values: dict[str, Any] = {
            "snapshot_id": snapshot_id,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload_json": dumps_json(payload),
            "widget": widget,
            "env": env,
            "user_id": doc.get("user_id"),
            "connection_scope_key": doc.get("connection_scope_key"),
        }
        self._widget_store(connection_id).upsert(snapshot_id, doc, typed_values=typed_values)
        return updated.isoformat()

    def _write(
        self,
        table: str,
        snapshot_id: str,
        widget: str,
        env: str,
        payload: dict[str, Any],
        *,
        ttl_seconds: int,
        snapshot_version: int,
        extra: dict[str, Any] | None = None,
    ) -> str:
        updated = _now()
        expires = updated + timedelta(seconds=max(1, int(ttl_seconds)))
        doc = {
            "snapshot_id": snapshot_id,
            "doc_id": snapshot_id,
            "widget": widget,
            "env": env,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload": payload,
            **(extra or {}),
        }
        typed_values: dict[str, Any] = {
            "snapshot_id": snapshot_id,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload_json": dumps_json(payload),
        }
        if table == "widget_snapshots":
            typed_values.update({
                "widget": widget,
                "env": env,
                "user_id": doc.get("user_id"),
                "connection_scope_key": doc.get("connection_scope_key"),
            })
        elif table == "executive_snapshots":
            typed_values.update({
                "user_id": doc.get("user_id"),
                "connection_scope_key": doc.get("connection_scope_key"),
            })
        else:
            typed_values.update({
                "connection_id": doc.get("connection_id"),
                "datasource": doc.get("datasource"),
                "table_name": doc.get("table_name"),
            })
            if table == "column_lineage_snapshots":
                typed_values["columns_key"] = doc.get("columns_key")
        self._store(table).upsert(
            snapshot_id,
            doc,
            typed_values=typed_values,
        )
        return updated.isoformat()

    def _read(self, table: str, snapshot_id: str, expected_widget: str | None = None) -> dict[str, Any] | None:
        doc = self._store(table).get(snapshot_id)
        if not doc:
            return None
        if expected_widget and doc.get("widget") != expected_widget:
            return None
        return doc

    def _lineage_store(self, connection_id: str | None) -> DatabricksDeltaStore:
        if connection_id:
            from app.providers.databricks.connection_runtime import resolve_connection_runtime
            from app.providers.databricks.ddl import ensure_table
            from app.providers.databricks.delta_store import store_for_connection

            runtime = resolve_connection_runtime(connection_id, "databricks")
            ensure_table(runtime.client, runtime.catalog_name, "snapshots", "lineage_snapshots")
            return store_for_connection(
                connection_id,
                "snapshots",
                "lineage_snapshots",
                key_column="snapshot_id",
            )
        return self._store("lineage_snapshots")

    def read_lineage_snapshot(self, datasource: str, connection_key: str, table_name: str) -> dict[str, Any] | None:
        sid = lineage_snapshot_document_id(datasource, connection_key, table_name)
        doc = self._lineage_store(connection_key or None).get(sid)
        if not doc:
            return None
        if doc.get("widget") and doc.get("widget") != "lineage-table":
            return None
        return doc

    def write_lineage_snapshot(
        self,
        *,
        datasource: str,
        connection_key: str,
        table_name: str,
        env: str,
        ttl_seconds: int,
        snapshot_version: int,
        payload: dict[str, Any],
        refresh_correlation_id: str | None = None,
        freshness_top_level: dict[str, Any] | None = None,
    ) -> str:
        sid = lineage_snapshot_document_id(datasource, connection_key, table_name)
        updated = _now()
        expires = updated + timedelta(seconds=max(1, int(ttl_seconds)))
        doc = {
            "snapshot_id": sid,
            "doc_id": sid,
            "widget": "lineage-table",
            "env": env,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload": payload,
            "datasource": datasource,
            "table_name": table_name,
            "connection_id": connection_key or None,
            "refresh_correlation_id": refresh_correlation_id,
            **(freshness_top_level or {}),
        }
        typed_values: dict[str, Any] = {
            "snapshot_id": sid,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload_json": dumps_json(payload),
            "connection_id": connection_key or None,
            "datasource": datasource,
            "table_name": table_name,
        }
        self._lineage_store(connection_key or None).upsert(sid, doc, typed_values=typed_values)
        return updated.isoformat()

    def materialize_lineage_snapshot(self, datasource: str, connection_key: str, table_name: str, env: str, payload: dict[str, Any], *, ttl_seconds: int | None = None, snapshot_version: int = 1, refresh_correlation_id: str | None = None, last_refresh_reason: str | None = None) -> None:
        self.write_lineage_snapshot(
            datasource=datasource,
            connection_key=connection_key,
            table_name=table_name,
            env=env,
            ttl_seconds=ttl_seconds or _DEFAULT_LINEAGE_TTL_SEC,
            snapshot_version=snapshot_version,
            payload={k: v for k, v in payload.items() if k != "_meta"},
            refresh_correlation_id=refresh_correlation_id,
            freshness_top_level={"last_refresh_reason": last_refresh_reason} if last_refresh_reason else None,
        )

    def _drilldown_store(self, connection_id: str | None) -> DatabricksDeltaStore:
        if connection_id:
            from app.providers.databricks.connection_runtime import resolve_connection_runtime
            from app.providers.databricks.ddl import ensure_table
            from app.providers.databricks.delta_store import store_for_connection

            runtime = resolve_connection_runtime(connection_id, "databricks")
            ensure_table(runtime.client, runtime.catalog_name, "snapshots", "drilldown_snapshots")
            return store_for_connection(
                connection_id,
                "snapshots",
                "drilldown_snapshots",
                key_column="snapshot_id",
            )
        return self._store("drilldown_snapshots")

    def read_drilldown_snapshot(self, datasource: str, connection_key: str, table_name: str) -> dict[str, Any] | None:
        sid = asset_drilldown_snapshot_document_id(datasource, connection_key, table_name)
        doc = self._drilldown_store(connection_key or None).get(sid)
        if not doc:
            return None
        if doc.get("widget") and doc.get("widget") != "asset-drilldown":
            return None
        return doc

    def write_drilldown_snapshot(
        self,
        *,
        datasource: str,
        connection_key: str,
        table_name: str,
        env: str,
        ttl_seconds: int,
        snapshot_version: int,
        payload: dict[str, Any],
        refresh_correlation_id: str | None = None,
    ) -> str:
        sid = asset_drilldown_snapshot_document_id(datasource, connection_key, table_name)
        updated = _now()
        expires = updated + timedelta(seconds=max(1, int(ttl_seconds)))
        doc = {
            "snapshot_id": sid,
            "doc_id": sid,
            "widget": "asset-drilldown",
            "env": env,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload": payload,
            "datasource": datasource,
            "table_name": table_name,
            "connection_id": connection_key or None,
            "refresh_correlation_id": refresh_correlation_id,
        }
        typed_values: dict[str, Any] = {
            "snapshot_id": sid,
            "updated_at": updated.isoformat(),
            "expires_at": expires.isoformat(),
            "snapshot_version": snapshot_version,
            "payload_json": dumps_json(payload),
            "connection_id": connection_key or None,
            "datasource": datasource,
            "table_name": table_name,
        }
        self._drilldown_store(connection_key or None).upsert(sid, doc, typed_values=typed_values)
        return updated.isoformat()

    def materialize_drilldown_snapshot(self, datasource: str, connection_key: str, table_name: str, env: str, payload: dict[str, Any], *, ttl_seconds: int | None = None, snapshot_version: int = 1, refresh_correlation_id: str | None = None) -> None:
        self.write_drilldown_snapshot(
            datasource=datasource,
            connection_key=connection_key,
            table_name=table_name,
            env=env,
            ttl_seconds=ttl_seconds or _DEFAULT_DRILLDOWN_TTL_SEC,
            snapshot_version=snapshot_version,
            payload={k: v for k, v in payload.items() if k != "_meta"},
            refresh_correlation_id=refresh_correlation_id,
        )

    def delete_drilldown_snapshot(self, datasource: str, connection_key: str, table_name: str) -> bool:
        return self._drilldown_store(connection_key or None).delete(
            asset_drilldown_snapshot_document_id(datasource, connection_key, table_name)
        )

    def read_column_lineage_snapshot(self, datasource: str, connection_key: str, table_name: str, columns_key: str) -> dict[str, Any] | None:
        return self._read("column_lineage_snapshots", column_lineage_snapshot_document_id(datasource, connection_key, table_name, columns_key))

    def write_column_lineage_snapshot(self, *, datasource: str, connection_key: str, table_name: str, columns_key: str, env: str, ttl_seconds: int, snapshot_version: int, payload: dict[str, Any], refresh_correlation_id: str | None = None) -> str:
        return self._write("column_lineage_snapshots", column_lineage_snapshot_document_id(datasource, connection_key, table_name, columns_key), "column-lineage-table", env, payload, ttl_seconds=ttl_seconds, snapshot_version=snapshot_version, extra={"datasource": datasource, "table_name": table_name, "connection_id": connection_key or None, "columns_key": columns_key, "refresh_correlation_id": refresh_correlation_id})

    def materialize_column_lineage_snapshot(self, datasource: str, connection_key: str, table_name: str, columns_key: str, env: str, payload: dict[str, Any], *, ttl_seconds: int | None = None, snapshot_version: int = 1, refresh_correlation_id: str | None = None) -> None:
        self.write_column_lineage_snapshot(datasource=datasource, connection_key=connection_key, table_name=table_name, columns_key=columns_key, env=env, ttl_seconds=ttl_seconds or _DEFAULT_COLUMN_LINEAGE_TTL_SEC, snapshot_version=snapshot_version, payload={k: v for k, v in payload.items() if k != "_meta"}, refresh_correlation_id=refresh_correlation_id)

    def read_upstream_health_snapshot(self, env: str, datasource: str, connection_key: str, table_name: str) -> dict[str, Any] | None:
        doc = self._read("upstream_health_snapshots", upstream_health_snapshot_document_id(datasource, connection_key, table_name))
        return doc if doc and doc.get("env") == env else None

    def write_upstream_health_snapshot(self, *, env: str, datasource: str, connection_key: str, table_name: str, ttl_seconds: int, snapshot_version: int, payload: dict[str, Any]) -> str:
        return self._write("upstream_health_snapshots", upstream_health_snapshot_document_id(datasource, connection_key, table_name), "upstream-health-table", env, payload, ttl_seconds=ttl_seconds, snapshot_version=snapshot_version, extra={"datasource": datasource, "table_name": table_name, "connection_id": connection_key or None})

    def stream_lineage_table_snapshots(self, limit: int) -> list[tuple[str, dict[str, Any]]]:
        return self._store("lineage_snapshots").stream()[:limit]

    def merge_lineage_snapshot_fields(self, doc_id: str, fields: dict[str, Any]) -> None:
        doc = self._store("lineage_snapshots").get(doc_id) or {"snapshot_id": doc_id}
        doc.update(fields)
        self._store("lineage_snapshots").upsert(doc_id, doc)

    @property
    def default_kpi_ttl_sec(self) -> int:
        return _DEFAULT_KPI_TTL_SEC

    @property
    def default_priority_assets_ttl_sec(self) -> int:
        return _DEFAULT_PRIORITY_ASSETS_TTL_SEC

    @property
    def default_rule_trends_ttl_sec(self) -> int:
        return _DEFAULT_RULE_TRENDS_TTL_SEC

    @property
    def default_feed_failures_ttl_sec(self) -> int:
        return _DEFAULT_FEED_FAILURES_TTL_SEC

    @property
    def default_executive_ttl_sec(self) -> int:
        return _DEFAULT_EXECUTIVE_TTL_SEC

    @property
    def default_governance_ttl_sec(self) -> int:
        return _DEFAULT_GOVERNANCE_TTL_SEC

    def kpi_connection_scope_key(self, active_ids: list[str] | None) -> str:
        if active_ids is None:
            return "ALL"
        if not active_ids:
            return "EMPTY"
        return hashlib.sha256(json.dumps(sorted(active_ids), separators=(",", ":")).encode()).hexdigest()[:28]

    def is_kpi_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_priority_assets_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_rule_trends_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_feed_failures_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_executive_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def is_governance_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool:
        return self.is_fresh(data, ttl_sec=ttl_sec)

    def get_kpi_context_snapshot(self, user_id: str, scope_key: str) -> dict[str, Any] | None:
        return self._read("widget_snapshots", kpi_snapshot_document_id(user_id, scope_key), "kpi-context")

    def get_priority_assets_snapshot(self, user_id: str, scope_key: str, limit: int) -> dict[str, Any] | None:
        return self._read("widget_snapshots", priority_assets_snapshot_document_id(user_id, scope_key, limit), "priority-assets")

    def get_rule_trends_snapshot(self, user_id: str, scope_key: str, days: int) -> dict[str, Any] | None:
        return self._read("widget_snapshots", rule_trends_snapshot_document_id(user_id, scope_key, days), "rule-trends")

    def get_feed_failures_snapshot(self, user_id: str, scope_key: str, limit: int) -> dict[str, Any] | None:
        return self._read("widget_snapshots", feed_failures_snapshot_document_id(user_id, scope_key, limit), "feed-failures")

    def get_executive_snapshot(self, user_id: str, scope_key: str) -> dict[str, Any] | None:
        return self._read("executive_snapshots", executive_snapshot_document_id(user_id, scope_key), "executive")

    def get_governance_snapshot(
        self,
        user_id: str,
        scope_key: str,
        mode: str,
        failure_hours: int,
        *,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        sid = governance_snapshot_document_id(user_id, scope_key, mode, failure_hours)
        return self._read_widget(sid, "governance", connection_id=connection_id)

    def materialize_kpi_context_snapshot(self, user_id: str, scope_key: str, env: str, payload: dict[str, Any], **kwargs: Any) -> None:
        self._write("widget_snapshots", kpi_snapshot_document_id(user_id, scope_key), "kpi-context", env, payload, ttl_seconds=_DEFAULT_KPI_TTL_SEC, snapshot_version=int(kwargs.get("snapshot_version", 1)), extra={"user_id": user_id, "connection_scope_key": scope_key})

    def materialize_priority_assets_snapshot(self, user_id: str, scope_key: str, limit: int, env: str, payload: dict[str, Any], **kwargs: Any) -> None:
        self._write("widget_snapshots", priority_assets_snapshot_document_id(user_id, scope_key, limit), "priority-assets", env, payload, ttl_seconds=_DEFAULT_PRIORITY_ASSETS_TTL_SEC, snapshot_version=int(kwargs.get("snapshot_version", 1)), extra={"user_id": user_id, "connection_scope_key": scope_key, "limit": limit})

    def materialize_rule_trends_snapshot(self, user_id: str, scope_key: str, days: int, env: str, payload: dict[str, Any], **kwargs: Any) -> None:
        self._write("widget_snapshots", rule_trends_snapshot_document_id(user_id, scope_key, days), "rule-trends", env, payload, ttl_seconds=_DEFAULT_RULE_TRENDS_TTL_SEC, snapshot_version=int(kwargs.get("snapshot_version", 1)), extra={"user_id": user_id, "connection_scope_key": scope_key, "days": days})

    def materialize_feed_failures_snapshot(self, user_id: str, scope_key: str, limit: int, env: str, payload: dict[str, Any], **kwargs: Any) -> None:
        self._write("widget_snapshots", feed_failures_snapshot_document_id(user_id, scope_key, limit), "feed-failures", env, payload, ttl_seconds=_DEFAULT_FEED_FAILURES_TTL_SEC, snapshot_version=int(kwargs.get("snapshot_version", 1)), extra={"user_id": user_id, "connection_scope_key": scope_key, "limit": limit})

    def materialize_executive_snapshot(self, user_id: str, scope_key: str, env: str, payload: dict[str, Any], **kwargs: Any) -> None:
        self._write("executive_snapshots", executive_snapshot_document_id(user_id, scope_key), "executive", env, {k: v for k, v in payload.items() if k != "_meta"}, ttl_seconds=_DEFAULT_EXECUTIVE_TTL_SEC, snapshot_version=int(kwargs.get("snapshot_version", 1)), extra={"user_id": user_id, "connection_scope_key": scope_key})

    def materialize_governance_snapshot(
        self,
        user_id: str,
        scope_key: str,
        mode: str,
        failure_hours: int,
        env: str,
        payload: dict[str, Any],
        **kwargs: Any,
    ) -> None:
        connection_id = kwargs.get("connection_id")
        clean = {k: v for k, v in payload.items() if k not in ("_meta", "_build_meta")}
        self._write_widget(
            connection_id=str(connection_id) if connection_id else None,
            snapshot_id=governance_snapshot_document_id(user_id, scope_key, mode, failure_hours),
            widget="governance",
            env=env,
            payload=clean,
            ttl_seconds=int(kwargs.get("ttl_seconds") or _DEFAULT_GOVERNANCE_TTL_SEC),
            snapshot_version=int(kwargs.get("snapshot_version", 1)),
            extra={
                "user_id": user_id,
                "connection_scope_key": scope_key,
                "mode": mode,
                "failure_hours": int(failure_hours),
            },
        )
