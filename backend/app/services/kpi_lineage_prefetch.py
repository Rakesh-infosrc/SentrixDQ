"""Prefetch column lineage + table context during KPI dashboard discovery."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

logger = logging.getLogger(__name__)


def _fetch_one_table(
    *,
    table_name: str,
    columns: list[str],
    exec_ds: str,
    exec_cid: str,
) -> tuple[str, dict[str, Any] | None]:
    cols = [c for c in columns if c and c != "[Record Count]"]
    if not cols:
        cols = ["*"]

    try:
        from app.services.lineage_service import LineageService
        from app.services.kpi_service import KPIService
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        from app.services.platform.store_factory import get_secret_store

        creds = get_secret_store().load_secret(exec_ds, exec_cid) or {}
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        connector = DatabricksLakeviewConnector(host, token) if host and token else None

        column_lineage: list[dict[str, Any]] = []
        asset: dict[str, Any] = {}
        ds_norm = (exec_ds or "").strip().lower()

        context: dict[str, Any] = {"table_name": table_name}
        if connector:
            kpi = KPIService(connector)
            target_cols = None if "*" in cols else cols
            context = kpi.fetch_table_context(
                table_name,
                exec_ds,
                exec_cid,
                target_cols=target_cols,
                skip_profiling=True,
            )

        if ds_norm not in ("bigquery", "bq"):
            svc = LineageService(exec_ds, exec_cid)
            lineage_cols = cols
            if "*" in cols or not lineage_cols:
                lineage_cols = [
                    str(s.get("col"))
                    for s in (context.get("schema_summary") or [])
                    if s.get("col")
                ]
            if lineage_cols:
                col_res = svc.get_column_lineage(table_name, lineage_cols)
                column_lineage = [
                    {**c, "name": c.get("name") or c.get("column")}
                    for c in (col_res.get("columns") or [])
                ]

            try:
                asset = svc.get_table_metadata(table_name) or {}
            except Exception as ae:
                logger.debug("[kpi_prefetch] asset metadata skip %s: %s", table_name, ae)

        combined = {
            **context,
            **asset,
            "table_name": table_name,
            "column_lineage": column_lineage,
        }
        return table_name, combined
    except Exception as e:
        logger.warning("[kpi_prefetch] failed for %s: %s", table_name, e)
        return table_name, None


def prefetch_widget_table_lineage_details(
    widgets: list[dict[str, Any]],
    *,
    exec_ds: str,
    exec_cid: str,
    max_workers: int = 5,
) -> dict[str, dict[str, Any]]:
    """
    Build table_name → { column_lineage, schema_summary, … } for all widget lineage tables.

    Runs during dashboard analysis so node clicks in the lineage modal are instant.
    """
    tables_columns: dict[str, set[str]] = {}
    for widget in widgets:
        for item in widget.get("lineage") or []:
            tname = str(item.get("table_name") or "").strip()
            if not tname:
                continue
            tables_columns.setdefault(tname, set())
            for col in item.get("columns") or []:
                if col:
                    tables_columns[tname].add(str(col))

    if not tables_columns:
        return {}

    out: dict[str, dict[str, Any]] = {}
    workers = min(max_workers, max(1, len(tables_columns)))

    def _task(table: str, cols: set[str]) -> tuple[str, dict[str, Any] | None]:
        return _fetch_one_table(
            table_name=table,
            columns=sorted(cols),
            exec_ds=exec_ds,
            exec_cid=exec_cid,
        )

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(_task, table, cols): table
            for table, cols in tables_columns.items()
        }
        for future in as_completed(futures):
            table_name, detail = future.result()
            if detail:
                out[table_name] = detail

    logger.info(
        "[kpi_prefetch] warmed %s/%s tables for ds=%s",
        len(out),
        len(tables_columns),
        exec_ds,
    )
    return out
