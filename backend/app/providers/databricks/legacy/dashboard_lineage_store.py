"""Databricks-backed dashboard lineage store with Firestore-compatible API."""

from __future__ import annotations

from typing import Any

from app.providers.databricks.legacy.firestore_compat import (
    DELETE_FIELD,
    SERVER_TIMESTAMP,
    ArrayUnion,
    CollectionReference,
    FirestoreClientShim,
    Increment,
)

_EXTRACTION_STATUS_DOC = "_extraction_status"


class DatabricksDashboardLineageStore:
    def __init__(self) -> None:
        self.client = FirestoreClientShim()
        self.lineage_col = CollectionReference("dashboard_lineage")

    @property
    def server_timestamp(self) -> Any:
        return SERVER_TIMESTAMP

    @property
    def delete_field(self) -> Any:
        return DELETE_FIELD

    def array_union(self, values: list[Any]) -> Any:
        return ArrayUnion(values)

    def increment(self, n: int) -> Any:
        return Increment(n)

    def dashboards_col(self) -> Any:
        return CollectionReference("dashboards")

    def lineage_col_at(self, collection_name: str = "dashboard_lineage") -> Any:
        return CollectionReference(collection_name)

    def dashboards_col_for(self, connection_id: str | None) -> Any:
        return CollectionReference("dashboards", connection_id=connection_id)

    def lineage_col_for(self, connection_id: str | None) -> Any:
        return CollectionReference("dashboard_lineage", connection_id=connection_id)

    def extraction_status_doc_id(self) -> str:
        return _EXTRACTION_STATUS_DOC


dashboard_lineage_store = DatabricksDashboardLineageStore()
