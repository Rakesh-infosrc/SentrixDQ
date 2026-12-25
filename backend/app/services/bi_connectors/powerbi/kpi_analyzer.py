"""KPI analysis for Power BI — dataset tables + warehouse lineage (no DAX/SQL export)."""

from __future__ import annotations

import logging
from typing import Any

from app.services.bi_connectors.powerbi_connector import PowerBiConnector
from app.services.lineage.lineage_snapshot_graph import attach_lineage_dags_to_widgets

logger = logging.getLogger(__name__)

_WAREHOUSE_DS_MAP = {
    "DATABRICKS": "databricks",
    "SNOWFLAKE": "snowflake",
    "BIGQUERY": "bigquery",
}


def _resolve_warehouse_link(
    creds: dict[str, Any],
    hints: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    explicit_ds = (creds.get("linked_warehouse_datasource") or "").strip().lower()
    explicit_cid = (creds.get("linked_warehouse_connection_id") or "").strip()
    if explicit_ds and explicit_cid:
        return explicit_cid, explicit_ds

    for key in ("linked_bigquery_connection_id", "linked_databricks_connection_id", "linked_snowflake_connection_id"):
        cid = (creds.get(key) or "").strip()
        if cid:
            if "bigquery" in key:
                return cid, "bigquery"
            if "databricks" in key:
                return cid, "databricks"
            if "snowflake" in key:
                return cid, "snowflake"

    kinds = {h.get("warehouse_kind") for h in hints if h.get("warehouse_kind")}
    for kind in kinds:
        ds = _WAREHOUSE_DS_MAP.get(str(kind))
        if not ds:
            continue
        from app.services.platform.store_factory import get_connections_store

        for c in get_connections_store().list_connections(ds):
            if c.get("is_active") is False or c.get("test_status") == "failed":
                continue
            cid = c.get("id")
            if cid:
                return str(cid), ds
    return None, None


def _table_lineage_entries(
    tables: list[dict[str, Any]],
    hints: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build lineage table names — prefer schema.table from dataset + warehouse database."""
    db = ""
    for h in hints:
        if h.get("database"):
            db = str(h["database"]).strip()
            break

    entries: list[dict[str, Any]] = []
    for t in tables:
        name = str(t.get("name") or "").strip()
        if not name:
            continue
        if name.count(".") >= 2:
            fqn = name.lower()
        elif db and "." in db:
            fqn = f"{db}.{name}".lower() if not name.startswith(db) else name.lower()
        elif db:
            fqn = f"{db}.{name}".lower()
        else:
            fqn = name.lower()
        entries.append(
            {
                "table_name": fqn,
                "columns": list(t.get("columns") or [])[:20],
                "from_ai": False,
                "synthetic": True,
            }
        )
    return entries


async def analyze_powerbi_dashboard(
    *,
    report_id: str,
    bi_connection_id: str,
    creds: dict[str, Any],
) -> dict[str, Any]:
    connector = PowerBiConnector(creds)
    meta = await connector.extract_report_metadata(report_id)

    hints = meta.get("warehouse_hints") or []
    linked_cid, linked_ds = _resolve_warehouse_link(creds, hints)

    tables = meta.get("tables") or []
    lineage_entries = _table_lineage_entries(tables, hints)

    widgets: list[dict[str, Any]] = []
    for idx, t in enumerate(tables):
        tname = str(t.get("name") or f"table_{idx}")
        cols = t.get("columns") or []
        w_lineage = [
            e for e in lineage_entries if e["table_name"].split(".")[-1] == tname.lower()
            or e["table_name"] == tname.lower()
        ] or lineage_entries[idx : idx + 1]

        impact = 3 if cols and any(
            k in str(c).lower() for c in cols for k in ("amount", "revenue", "sales", "total", "count")
        ) else 2

        widgets.append(
            {
                "widget_id": f"pbi_{report_id}_{idx}",
                "title": tname.replace("_", " ").title(),
                "type": "semantic_model_table",
                "impact_score": impact,
                "lineage": w_lineage or [{"table_name": tname, "columns": cols, "synthetic": True}],
                "total_tables": len(w_lineage or [tname]),
                "total_columns": len(cols),
                "dataset_ids": [meta.get("dataset_id") or ""],
                "sql": "",
                "data_recipe": {
                    "strategy": "powerbi_semantic_model",
                    "report_id": report_id,
                    "dataset_id": meta.get("dataset_id"),
                    "table": tname,
                    "columns": cols,
                    "datasources": meta.get("datasources"),
                },
            }
        )

    if not widgets and lineage_entries:
        widgets.append(
            {
                "widget_id": f"pbi_{report_id}_dataset",
                "title": meta.get("report_name") or "Power BI Dataset",
                "type": "dataset",
                "impact_score": 2,
                "lineage": lineage_entries,
                "total_tables": len(lineage_entries),
                "total_columns": 0,
                "dataset_ids": [meta.get("dataset_id") or ""],
                "sql": "",
                "data_recipe": {"strategy": "powerbi_dataset", "datasources": meta.get("datasources")},
            }
        )

    if linked_cid and linked_ds:
        attach_lineage_dags_to_widgets(
            widgets,
            datasource=linked_ds,
            connection_id=linked_cid,
            max_depth=3,
        )

    global_tables = {e["table_name"] for w in widgets for e in w.get("lineage") or []}

    return {
        "dashboard_id": report_id,
        "dashboard_title": meta.get("report_name") or "Power BI Report",
        "total_widgets": len(widgets),
        "widgets": widgets,
        "total_tables_found": len(global_tables),
        "top_tables_count": len(global_tables),
        "powerbi_metadata": meta,
        "lineage_datasource": linked_ds,
        "lineage_connection_id": linked_cid,
    }
