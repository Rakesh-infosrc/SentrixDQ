"""
Warehouse-agnostic column lineage payload for workers and APIs (Phase 5).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def compute_column_lineage_payload(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    target_columns: list[str],
) -> dict[str, Any]:
    ds = (datasource or "").strip().lower()
    if ds in ("bigquery", "bq"):
        from app.services.lineage.extractors.bigquery_column_lineage import compute_bigquery_column_lineage

        return compute_bigquery_column_lineage(
            connection_id=connection_id,
            table_name=table_name,
            target_columns=target_columns,
        )

    from app.services.lineage_service import LineageService

    service = LineageService(datasource, connection_id)
    return service.get_column_lineage(table_name, target_columns)


def format_column_lineage_response(
    *,
    table_name: str,
    target_columns: list[str],
    sources_by_column: dict[str, list[dict[str, str]]],
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    columns = []
    for col in target_columns:
        columns.append(
            {
                "column": col,
                "sources": list(sources_by_column.get(col) or []),
            }
        )
    out: dict[str, Any] = {"table": table_name, "columns": columns}
    if provenance:
        out["provenance"] = provenance
    return out
