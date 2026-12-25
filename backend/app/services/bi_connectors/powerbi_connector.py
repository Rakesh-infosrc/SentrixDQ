"""
Power BI connector — reports, semantic model tables, and datasource (warehouse) hints.

Uses Power BI REST API with a service principal (tenant + client id + secret).
Does not use Databricks Lakeview or widget SQL parsing.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.services.bi_connectors.powerbi_client import PowerBiClient

logger = logging.getLogger(__name__)


def _client_from_creds(creds: dict[str, Any]) -> PowerBiClient:
    return PowerBiClient(
        tenant_id=creds.get("powerbi_tenant_id") or "",
        client_id=creds.get("powerbi_client_id") or "",
        client_secret=creds.get("powerbi_client_secret") or "",
        workspace_id=creds.get("powerbi_workspace_id") or None,
    )


def _parse_warehouse_hints(datasource: dict[str, Any]) -> dict[str, Any]:
    """Extract warehouse connection hints from a Power BI dataset datasource."""
    ds_type = str(datasource.get("datasourceType") or datasource.get("type") or "UNKNOWN")
    details = datasource.get("connectionDetails") or {}
    if isinstance(details, dict):
        norm = {str(k).lower(): v for k, v in details.items()}
    else:
        norm = {}

    server = str(norm.get("server") or norm.get("url") or norm.get("host") or "").strip()
    database = str(norm.get("database") or norm.get("dbname") or "").strip()
    path = str(norm.get("path") or "").strip()
    account = str(norm.get("account") or "").strip()

    warehouse_kind = "UNKNOWN"
    blob = f"{ds_type} {server} {database} {path}".lower()
    if "databricks" in blob or "azuredatabricks" in blob:
        warehouse_kind = "DATABRICKS"
    elif "snowflake" in blob:
        warehouse_kind = "SNOWFLAKE"
    elif "bigquery" in blob or "googleapis" in blob:
        warehouse_kind = "BIGQUERY"
    elif ds_type.lower() in ("sql", "azuresql", "synapse") or "database.windows.net" in blob:
        warehouse_kind = "SQL"

    table_refs: list[str] = []
    if database and "." in database and database.count(".") >= 2:
        table_refs.append(database.lower())
    elif database and server:
        table_refs.append(f"{database}".lower())

    return {
        "datasource_type": ds_type,
        "warehouse_kind": warehouse_kind,
        "server": server,
        "database": database,
        "path": path,
        "account": account,
        "table_refs": table_refs,
    }


class PowerBiConnector:
    def __init__(self, creds: dict[str, Any]):
        self._creds = creds
        self._client = _client_from_creds(creds)

    async def test_connection(self) -> dict[str, Any]:
        try:
            data = await self._client.get_json("reports")
            reports = data.get("value") or []
            n = len(reports)
            if n == 0:
                return {
                    "status": "failed",
                    "message": "Connected to Power BI but no reports found in this workspace.",
                    "latency_ms": None,
                }
            return {
                "status": "success",
                "message": f"Power BI connected. Found {n} report(s).",
                "latency_ms": None,
            }
        except Exception as e:
            logger.warning("Power BI test failed: %s", e)
            return {"status": "failed", "message": str(e), "latency_ms": None}

    async def fetch_dashboards(self) -> list[dict[str, str]]:
        data = await self._client.get_json("reports")
        out: list[dict[str, str]] = []
        for r in data.get("value") or []:
            rid = str(r.get("id") or "")
            name = str(r.get("name") or rid or "Untitled report")
            if not rid:
                continue
            out.append(
                {
                    "title": name,
                    "id": rid,
                    "label": name,
                    "value": rid,
                    "dataset_id": str(r.get("datasetId") or ""),
                    "web_url": str(r.get("webUrl") or ""),
                }
            )
        return out

    async def extract_report_metadata(self, report_id: str) -> dict[str, Any]:
        """
        Report → dataset → tables + datasources (warehouse hints).
        """
        reports_data = await self._client.get_json("reports")
        report = next(
            (r for r in (reports_data.get("value") or []) if str(r.get("id")) == str(report_id)),
            None,
        )
        if not report:
            raise ValueError(f"Power BI report {report_id} not found")

        dataset_id = str(report.get("datasetId") or "")
        report_name = str(report.get("name") or "Power BI Report")

        tables: list[dict[str, Any]] = []
        datasources: list[dict[str, Any]] = []
        warehouse_hints: list[dict[str, Any]] = []

        if dataset_id:
            try:
                tdata = await self._client.get_json(f"datasets/{dataset_id}/tables")
                for t in tdata.get("value") or []:
                    tname = str(t.get("name") or "")
                    if not tname:
                        continue
                    columns = [
                        str(c.get("name") or "")
                        for c in (t.get("columns") or [])
                        if c.get("name")
                    ]
                    tables.append({"name": tname, "columns": columns})
            except Exception as e:
                logger.warning("Power BI dataset tables failed: %s", e)

            try:
                ddata = await self._client.get_json(f"datasets/{dataset_id}/datasources")
                for ds in ddata.get("value") or []:
                    hint = _parse_warehouse_hints(ds)
                    datasources.append(
                        {
                            "datasource_id": str(ds.get("datasourceId") or ""),
                            "gateway_id": str(ds.get("gatewayId") or ""),
                            **hint,
                        }
                    )
                    warehouse_hints.append(hint)
            except Exception as e:
                logger.warning("Power BI dataset datasources failed: %s", e)

        return {
            "report_id": report_id,
            "report_name": report_name,
            "report_url": str(report.get("webUrl") or ""),
            "dataset_id": dataset_id,
            "tables": tables,
            "datasources": datasources,
            "warehouse_hints": warehouse_hints,
        }
