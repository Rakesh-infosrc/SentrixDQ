"""
Governance snapshot repository contract.

Snapshots are read-model documents (lineage, drilldown, column lineage, etc.)
with advisory TTL based on ``updated_at``.
"""

from __future__ import annotations

from typing import Any, Protocol


class SnapshotRepository(Protocol):
    """
    Facade over per-widget Firestore snapshot stores (GCP today).

    Dashboard/governance services should use this interface — not ``firestore_*_snapshots_store``.
    """

    # --- TTL defaults (advisory; match Firestore store constants) ---
    @property
    def default_lineage_ttl_sec(self) -> int: ...

    @property
    def default_drilldown_ttl_sec(self) -> int: ...

    @property
    def default_column_lineage_ttl_sec(self) -> int: ...

    def is_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_lineage_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_drilldown_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_column_lineage_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_upstream_health_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    # --- Lineage table snapshots ---
    def read_lineage_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
    ) -> dict[str, Any] | None: ...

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
    ) -> str: ...

    def materialize_lineage_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
        env: str,
        payload: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
        snapshot_version: int = 1,
        refresh_correlation_id: str | None = None,
        last_refresh_reason: str | None = None,
    ) -> None: ...

    # --- Asset drilldown snapshots ---
    def read_drilldown_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
    ) -> dict[str, Any] | None: ...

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
    ) -> str: ...

    def delete_drilldown_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
    ) -> bool: ...

    def materialize_drilldown_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
        env: str,
        payload: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
        snapshot_version: int = 1,
        refresh_correlation_id: str | None = None,
    ) -> None: ...

    # --- Column lineage snapshots ---
    def read_column_lineage_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
        columns_key: str,
    ) -> dict[str, Any] | None: ...

    def write_column_lineage_snapshot(
        self,
        *,
        datasource: str,
        connection_key: str,
        table_name: str,
        columns_key: str,
        env: str,
        ttl_seconds: int,
        snapshot_version: int,
        payload: dict[str, Any],
        refresh_correlation_id: str | None = None,
    ) -> str: ...

    def materialize_column_lineage_snapshot(
        self,
        datasource: str,
        connection_key: str,
        table_name: str,
        columns_key: str,
        env: str,
        payload: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
        snapshot_version: int = 1,
        refresh_correlation_id: str | None = None,
    ) -> None: ...

    # --- Upstream health snapshots ---
    def read_upstream_health_snapshot(
        self,
        env: str,
        datasource: str,
        connection_key: str,
        table_name: str,
    ) -> dict[str, Any] | None: ...

    def write_upstream_health_snapshot(
        self,
        *,
        env: str,
        datasource: str,
        connection_key: str,
        table_name: str,
        ttl_seconds: int,
        snapshot_version: int,
        payload: dict[str, Any],
    ) -> str: ...

    def stream_lineage_table_snapshots(self, limit: int) -> list[tuple[str, dict[str, Any]]]: ...

    def merge_lineage_snapshot_fields(self, doc_id: str, fields: dict[str, Any]) -> None: ...

    # --- Dashboard widget snapshots ---
    @property
    def default_kpi_ttl_sec(self) -> int: ...

    @property
    def default_priority_assets_ttl_sec(self) -> int: ...

    @property
    def default_rule_trends_ttl_sec(self) -> int: ...

    @property
    def default_feed_failures_ttl_sec(self) -> int: ...

    @property
    def default_executive_ttl_sec(self) -> int: ...

    def kpi_connection_scope_key(self, active_ids: list[str] | None) -> str: ...

    def is_kpi_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_priority_assets_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_rule_trends_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_feed_failures_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def is_executive_snapshot_fresh(self, data: dict[str, Any], *, ttl_sec: int) -> bool: ...

    def get_kpi_context_snapshot(self, user_id: str, scope_key: str) -> dict[str, Any] | None: ...

    def get_priority_assets_snapshot(self, user_id: str, scope_key: str, limit: int) -> dict[str, Any] | None: ...

    def get_rule_trends_snapshot(self, user_id: str, scope_key: str, days: int) -> dict[str, Any] | None: ...

    def get_feed_failures_snapshot(self, user_id: str, scope_key: str, limit: int) -> dict[str, Any] | None: ...

    def get_executive_snapshot(self, user_id: str, scope_key: str) -> dict[str, Any] | None: ...

    def materialize_kpi_context_snapshot(
        self, user_id: str, scope_key: str, env: str, payload: dict[str, Any], **kwargs: Any
    ) -> None: ...

    def materialize_priority_assets_snapshot(
        self, user_id: str, scope_key: str, limit: int, env: str, payload: dict[str, Any], **kwargs: Any
    ) -> None: ...

    def materialize_rule_trends_snapshot(
        self, user_id: str, scope_key: str, days: int, env: str, payload: dict[str, Any], **kwargs: Any
    ) -> None: ...

    def materialize_feed_failures_snapshot(
        self, user_id: str, scope_key: str, limit: int, env: str, payload: dict[str, Any], **kwargs: Any
    ) -> None: ...

    def materialize_executive_snapshot(
        self, user_id: str, scope_key: str, env: str, payload: dict[str, Any], **kwargs: Any
    ) -> None: ...
