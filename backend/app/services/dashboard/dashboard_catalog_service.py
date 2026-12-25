"""Extract Databricks Lakeview dashboards into Delta catalog tables."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.dashboard_catalog_repository import DashboardCatalogRepository
from app.services.dashboard_lineage_service import (
    _extract_tables_from_sql,
    _normalize_databricks_host,
    _table_to_doc_id,
    lineage_sync_service,
)
from app.services.platform.store_factory import get_connections_store, get_secret_store

logger = logging.getLogger(__name__)


def _normalize_host_from_secret(secret: dict[str, Any]) -> str:
    return _normalize_databricks_host(
        str(secret.get("host") or secret.get("server_hostname") or "")
    )


def _widget_rows_from_metadata(
    *,
    connection_id: str,
    dashboard_id: str,
    dashboard_title: str,
    dashboard_url: str,
    raw_widgets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for w in raw_widgets:
        sql_list = w.get("sql_queries") or []
        sql_text = "\n".join(str(s) for s in sql_list if s).strip()
        if not sql_text:
            sql_text = str(w.get("sql") or "").strip()
        tables_used = sorted(_extract_tables_from_sql(sql_text)) if sql_text else []
        datasets = sorted(str(d) for d in (w.get("datasets") or []) if d)
        widget_type = str(w.get("type") or "unknown")
        rows.append(
            {
                "connection_id": connection_id,
                "dashboard_id": dashboard_id,
                "widget_id": str(w.get("widget_id") or w.get("id") or "unknown"),
                "widget_title": str(w.get("title") or "Untitled Widget"),
                "widget_type": widget_type,
                "sql_text": sql_text,
                "tables_used": tables_used,
                "datasets": datasets,
                "dashboard_title": dashboard_title,
                "dashboard_url": dashboard_url,
                "document": w,
            }
        )
    return rows


async def extract_dashboard_catalog_for_connection(
    connection_id: str,
    *,
    datasource: str = "databricks",
    build_lineage_index: bool = True,
    chunk_size: int = 8,
) -> dict[str, Any]:
    """
    Scan all Lakeview dashboards for a connection and persist to:
    - ``{catalog}.catalog.bi_dashboards``
    - ``{catalog}.catalog.bi_dashboard_widgets``

    Optionally rebuild per-table ``dashboard_lineage`` docs for Impact tab reads.
    """
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise ValueError(f"Connection not found: {connection_id}")

    secret = get_secret_store().load_secret(datasource, connection_id) or {}
    host = _normalize_host_from_secret(secret)
    token = str(secret.get("token") or secret.get("access_token") or "")
    if not host or not token:
        raise ValueError("Missing Databricks host or token for this connection.")

    from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector

    repo = DashboardCatalogRepository(connection_id, datasource=datasource)
    repo.ensure_tables()
    repo.clear_connection_rows()

    connector = DatabricksLakeviewConnector(host, token)
    dashboard_list = await connector.fetch_dashboards()

    dashboard_rows: list[dict[str, Any]] = []
    widget_rows: list[dict[str, Any]] = []
    table_to_dashboards: dict[str, list[dict[str, Any]]] = {}

    async def process_dashboard(meta: dict[str, Any]) -> None:
        did = str(meta.get("id") or "")
        if not did:
            return
        title = str(meta.get("title") or meta.get("label") or "Untitled Dashboard")
        url = f"{host}/sql/dashboardsv3/{did}"
        try:
            metadata = await connector.extract_full_metadata(did)
            raw_widgets = list(metadata.get("widgets") or [])
            title = str(metadata.get("title") or title)
        except Exception as exc:
            logger.warning("Dashboard %s metadata partial: %s", did, exc)
            raw_widgets = []

        widgets = _widget_rows_from_metadata(
            connection_id=connection_id,
            dashboard_id=did,
            dashboard_title=title,
            dashboard_url=url,
            raw_widgets=raw_widgets,
        )
        widget_rows.extend(widgets)
        dashboard_rows.append(
            {
                "dashboard_id": did,
                "dashboard_title": title,
                "dashboard_url": url,
                "widget_count": len(widgets),
                "document": {
                    "id": did,
                    "title": title,
                    "url": url,
                    "widgets": widgets,
                },
            }
        )

        if build_lineage_index:
            mapped = [
                {
                    "id": w["widget_id"],
                    "title": w["widget_title"],
                    "type": w["widget_type"],
                    "sql": w["sql_text"],
                }
                for w in widgets
            ]
            dash_base = {
                "id": did,
                "title": title,
                "url": url,
                "connection_id": connection_id,
                "connection_name": conn.get("connection_name") or connection_id,
                "widgets_count": len(mapped),
                "impact_score": min(5, max(1, len(mapped) // 2 or 1)),
            }
            for w, mapped_w in zip(widgets, mapped):
                for table in w.get("tables_used") or []:
                    tkey = str(table).lower().strip()
                    if not tkey:
                        continue
                    bucket = table_to_dashboards.setdefault(tkey, [])
                    existing = next((d for d in bucket if d.get("id") == did), None)
                    if existing:
                        if not any(x.get("id") == mapped_w["id"] for x in existing.get("widgets") or []):
                            existing.setdefault("widgets", []).append(mapped_w)
                    else:
                        entry = dict(dash_base)
                        entry["widgets"] = [mapped_w]
                        entry["impacted_widgets_count"] = 1
                        bucket.append(entry)

    for i in range(0, len(dashboard_list), chunk_size):
        chunk = dashboard_list[i : i + chunk_size]
        await asyncio.gather(*(process_dashboard(d) for d in chunk))

    repo.insert_dashboards(dashboard_rows)
    repo.insert_widgets(widget_rows)

    lineage_tables = 0
    if build_lineage_index:
        col = lineage_sync_service._col(connection_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        for table_fqn, dashboards in table_to_dashboards.items():
            doc_id = _table_to_doc_id(table_fqn)
            col.document(doc_id).set(
                {
                    "table_fqn": table_fqn,
                    "dashboards": dashboards,
                    "dashboard_count": len(dashboards),
                    "widget_count": sum(len(d.get("widgets") or []) for d in dashboards),
                    "extraction_status": "completed",
                    "lineage_cached": True,
                    "updated_at": now_iso,
                    "catalog_source": "bi_dashboard_widgets",
                },
                merge=True,
            )
            lineage_tables += 1

    return {
        "connection_id": connection_id,
        "connection_name": conn.get("connection_name"),
        "catalog": repo.catalog,
        "dashboards_scanned": len(dashboard_rows),
        "widgets_stored": len(widget_rows),
        "lineage_tables_indexed": lineage_tables,
        "tables": {
            "dashboards": f"{repo.catalog}.catalog.bi_dashboards",
            "widgets": f"{repo.catalog}.catalog.bi_dashboard_widgets",
        },
    }


def read_dashboard_catalog(
    connection_id: str,
    *,
    datasource: str = "databricks",
) -> dict[str, Any]:
    repo = DashboardCatalogRepository(connection_id, datasource=datasource)
    dashboards = repo.list_dashboards()
    return {
        "connection_id": connection_id,
        "dashboard_count": len(dashboards),
        "widget_count": repo.count_widgets(),
        "dashboards": dashboards,
        "catalog": repo.catalog,
    }


def read_widgets_for_table(
    connection_id: str,
    table_fqn: str,
    *,
    datasource: str = "databricks",
) -> dict[str, Any]:
    repo = DashboardCatalogRepository(connection_id, datasource=datasource)
    widgets = repo.list_widgets_for_table(table_fqn)
    by_dashboard: dict[str, dict[str, Any]] = {}
    for w in widgets:
        did = str(w.get("dashboard_id") or "")
        if did not in by_dashboard:
            by_dashboard[did] = {
                "id": did,
                "title": w.get("dashboard_title"),
                "url": w.get("dashboard_url"),
                "widgets": [],
            }
        by_dashboard[did]["widgets"].append(
            {
                "id": w.get("widget_id"),
                "title": w.get("widget_title"),
                "type": w.get("widget_type"),
                "sql": w.get("sql_text"),
                "tables_used": w.get("tables_used"),
            }
        )
    return {
        "connection_id": connection_id,
        "table_fqn": table_fqn,
        "dashboard_count": len(by_dashboard),
        "widget_count": len(widgets),
        "dashboards": list(by_dashboard.values()),
        "catalog": repo.catalog,
    }
