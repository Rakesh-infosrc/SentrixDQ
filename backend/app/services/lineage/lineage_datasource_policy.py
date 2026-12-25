"""
Warehouse routing policy for lineage (Phase 8).

Centralizes which datasources may use Unity Catalog / Lakeview vs provider snapshots.
"""

from __future__ import annotations


class UnsupportedWarehouseLineageError(ValueError):
    """Raised when a code path is invalid for the requested warehouse."""


def normalize_datasource(datasource: str) -> str:
    return (datasource or "").strip().lower()


def is_bigquery_datasource(datasource: str) -> bool:
    return normalize_datasource(datasource) in ("bigquery", "bq")


def is_databricks_datasource(datasource: str) -> bool:
    return normalize_datasource(datasource) in ("databricks", "dbx")


def uses_unity_catalog_lineage(datasource: str) -> bool:
    """True when LineageService / UC SQL is the intended backend."""
    return is_databricks_datasource(datasource)


def uses_lineage_snapshot_provider(datasource: str) -> bool:
    """True when LineageOrchestrationService + Firestore snapshots are used."""
    return is_bigquery_datasource(datasource) or is_databricks_datasource(datasource)


def assert_lineage_service_allowed(datasource: str) -> None:
    """Block accidental Unity Catalog calls for BigQuery."""
    if is_bigquery_datasource(datasource):
        raise UnsupportedWarehouseLineageError(
            "LineageService (Unity Catalog) is not supported for BigQuery. "
            "Use LineageOrchestrationService / snapshot APIs instead."
        )
