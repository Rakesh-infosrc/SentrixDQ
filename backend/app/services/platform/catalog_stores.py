"""Catalog persistence stores (Databricks Delta)."""

from __future__ import annotations

from typing import Any, Protocol


class CatalogInventoryStore(Protocol):
    def upsert_batch(
        self,
        env: str,
        datasource: str,
        connection_id: str,
        rows: list[dict[str, Any]],
        scan_run_id: str,
    ) -> int: ...

    def tombstone_missing(
        self,
        connection_id: str,
        datasource: str,
        scan_run_id: str,
        seen_qualified_names: set[str],
    ) -> int: ...

    def list_by_connection(
        self,
        connection_id: str,
        datasource: str | None = None,
        *,
        active_only: bool = True,
        limit: int = 5000,
    ) -> list[dict[str, Any]]: ...

    def count_active(self, connection_id: str, datasource: str | None = None) -> int: ...

    def get_connection_summary(self, connection_id: str, datasource: str | None = None) -> dict[str, Any]: ...


class CatalogScanRunStore(Protocol):
    def create_run(self, datasource: str, connection_id: str, trigger: str = "manual") -> dict[str, Any]: ...

    def mark_running(self, scan_run_id: str) -> None: ...

    def mark_finished(
        self,
        scan_run_id: str,
        status: str,
        *,
        tables_upserted: int = 0,
        tables_tombstoned: int = 0,
        error_message: str | None = None,
    ) -> None: ...

    def get_run(self, scan_run_id: str) -> dict[str, Any] | None: ...


class _DatabricksInventoryAdapter:
    def upsert_batch(self, env, datasource, connection_id, rows, scan_run_id):
        from app.providers.databricks.legacy import catalog_inventory_store as store

        return store.upsert_batch(env, datasource, connection_id, rows, scan_run_id)

    def tombstone_missing(self, connection_id, datasource, scan_run_id, seen_qualified_names):
        from app.providers.databricks.legacy import catalog_inventory_store as store

        return store.tombstone_missing(connection_id, datasource, scan_run_id, seen_qualified_names)

    def list_by_connection(self, connection_id, datasource=None, *, active_only=True, limit=5000):
        from app.providers.databricks.legacy import catalog_inventory_store as store

        return store.list_by_connection(connection_id, datasource, active_only=active_only, limit=limit)

    def count_active(self, connection_id, datasource=None):
        from app.providers.databricks.legacy import catalog_inventory_store as store

        return store.count_active(connection_id, datasource)

    def get_connection_summary(self, connection_id, datasource=None):
        from app.providers.databricks.legacy import catalog_inventory_store as store

        return store.get_connection_summary(connection_id, datasource)


class _DatabricksScanRunAdapter:
    def create_run(self, datasource, connection_id, trigger="manual"):
        from app.providers.databricks.legacy import catalog_scan_run_store as store

        return store.create_run(datasource, connection_id, trigger=trigger)

    def mark_running(self, scan_run_id):
        from app.providers.databricks.legacy import catalog_scan_run_store as store

        return store.mark_running(scan_run_id)

    def mark_finished(self, scan_run_id, status, *, tables_upserted=0, tables_tombstoned=0, error_message=None):
        from app.providers.databricks.legacy import catalog_scan_run_store as store

        return store.mark_finished(
            scan_run_id,
            status,
            tables_upserted=tables_upserted,
            tables_tombstoned=tables_tombstoned,
            error_message=error_message,
        )

    def get_run(self, scan_run_id):
        from app.providers.databricks.legacy import catalog_scan_run_store as store

        return store.get_run(scan_run_id)


def get_catalog_inventory_store() -> CatalogInventoryStore:
    return _DatabricksInventoryAdapter()


def get_catalog_scan_run_store() -> CatalogScanRunStore:
    return _DatabricksScanRunAdapter()
