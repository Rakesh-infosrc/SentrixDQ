"""Build KPI analysis results from Looker Studio metadata (no widget SQL)."""

from __future__ import annotations

import logging
from typing import Any

from app.services.bi_connectors.looker_studio.asset_client import LookerStudioAssetClient
from app.services.bi_connectors.looker_studio.metadata_extractor import LookerStudioMetadataExtractor
from app.services.bi_connectors.looker_studio.models import LookerStudioDashboardMetadata
from app.services.lineage.lineage_snapshot_graph import attach_lineage_dags_to_widgets

logger = logging.getLogger(__name__)


def _impact_score_for_kpi(name: str, source: str) -> int:
    low = name.lower()
    if source == "bq_column" or any(
        w in low for w in ("revenue", "sales", "profit", "kpi", "count", "total")
    ):
        return 3
    return 2


def widgets_from_metadata(meta: LookerStudioDashboardMetadata) -> list[dict[str, Any]]:
    """Map logical KPIs to KPI-validation widget shape (synthetic lineage, no SQL)."""
    widgets: list[dict[str, Any]] = []

    if not meta.kpis:
        for m in meta.mappings:
            lineage = [
                {
                    "table_name": t,
                    "columns": [],
                    "from_ai": False,
                    "synthetic": True,
                }
                for t in m.tables
            ]
            widgets.append(
                {
                    "widget_id": f"studio_ds_{m.datasource_id}",
                    "title": m.datasource_name,
                    "type": "datasource",
                    "impact_score": 2,
                    "lineage": lineage,
                    "total_tables": len(lineage),
                    "total_columns": 0,
                    "dataset_ids": [m.datasource_id],
                    "sql": "",
                    "data_recipe": {
                        "strategy": "looker_studio_datasource",
                        "datasource_id": m.datasource_id,
                        "tables": m.tables,
                        "mapping_confidence": m.mapping_confidence,
                    },
                }
            )
        return widgets

    for idx, kpi in enumerate(meta.kpis):
        lineage = [
            {
                "table_name": t,
                "columns": [c for c in kpi.fields if c],
                "from_ai": False,
                "synthetic": True,
            }
            for t in kpi.tables
        ]
        if not lineage and kpi.datasource_name and kpi.datasource_name.count(".") >= 2:
            lineage = [
                {
                    "table_name": kpi.datasource_name,
                    "columns": kpi.fields,
                    "from_ai": False,
                    "synthetic": True,
                }
            ]

        widgets.append(
            {
                "widget_id": f"studio_kpi_{idx}_{kpi.datasource_id}",
                "title": kpi.name,
                "type": "logical_metric",
                "impact_score": _impact_score_for_kpi(kpi.name, kpi.source),
                "lineage": lineage,
                "total_tables": len(lineage),
                "total_columns": len(kpi.fields),
                "dataset_ids": [kpi.datasource_id],
                "sql": "",
                "data_recipe": {
                    "strategy": "looker_studio_logical_kpi",
                    "kpi_name": kpi.name,
                    "datasource_id": kpi.datasource_id,
                    "datasource_name": kpi.datasource_name,
                    "connector_type": kpi.connector_type,
                    "tables": kpi.tables,
                    "fields": kpi.fields,
                    "source": kpi.source,
                },
            }
        )

    return widgets


async def analyze_looker_studio_dashboard(
    *,
    report_id: str,
    bi_connection_id: str,
    creds: dict[str, Any],
) -> dict[str, Any]:
    """
    Full KPI analysis for ``bi_looker_studio`` using datasource metadata + BQ lineage.
    """
    client = LookerStudioAssetClient(
        oauth_client_id=creds.get("looker_studio_oauth_client_id") or "",
        oauth_client_secret=creds.get("looker_studio_oauth_client_secret") or "",
        refresh_token=creds.get("looker_studio_refresh_token") or "",
    )
    extractor = LookerStudioMetadataExtractor(client, bi_creds=creds)
    meta = await extractor.extract_dashboard_metadata(report_id)
    widgets = widgets_from_metadata(meta)

    global_tables: set[str] = set()
    for w in widgets:
        for item in w.get("lineage") or []:
            t = item.get("table_name")
            if t:
                global_tables.add(str(t))

    if meta.linked_bigquery_connection_id and meta.linked_bigquery_datasource:
        attach_lineage_dags_to_widgets(
            widgets,
            datasource=meta.linked_bigquery_datasource,
            connection_id=meta.linked_bigquery_connection_id,
            max_depth=3,
        )

    return {
        "dashboard_id": report_id,
        "dashboard_title": meta.report.report_name,
        "total_widgets": len(widgets),
        "widgets": widgets,
        "total_tables_found": len(global_tables),
        "top_tables_count": len(global_tables),
        "looker_studio_metadata": meta.to_dict(),
        "lineage_datasource": meta.linked_bigquery_datasource,
        "lineage_connection_id": meta.linked_bigquery_connection_id,
    }
