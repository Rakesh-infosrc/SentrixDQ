"""Databricks Unity Catalog table-level lineage (upstream / downstream)."""

from __future__ import annotations

import logging
from typing import Any

from databricks import sql  # type: ignore

from app.services.platform.store_factory import get_secret_store

logger = logging.getLogger(__name__)


def _load_databricks_creds(datasource: str, connection_id: str) -> dict[str, str]:
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        raise ValueError("Missing Databricks credentials for lineage extraction")
    return {
        "host": (creds.get("host") or creds.get("server_hostname") or "").replace("https://", "").strip("/"),
        "token": creds.get("token") or creds.get("access_token") or "",
        "http_path": creds.get("http_path") or "",
    }


def fetch_upstream_table_ids(cursor: Any, table_name: str) -> list[str]:
    query = f"""
    SELECT DISTINCT source_table_full_name
    FROM system.access.table_lineage
    WHERE LOWER(target_table_full_name) = LOWER('{table_name}')
      AND source_table_full_name IS NOT NULL
    """
    cursor.execute(query)
    return [str(row[0]) for row in cursor.fetchall() if row and row[0]]


def fetch_downstream_table_ids(cursor: Any, table_name: str) -> list[str]:
    query = f"""
    SELECT DISTINCT target_table_full_name
    FROM system.access.table_lineage
    WHERE LOWER(source_table_full_name) = LOWER('{table_name}')
      AND target_table_full_name IS NOT NULL
    """
    cursor.execute(query)
    return [str(row[0]) for row in cursor.fetchall() if row and row[0]]


def extract_uc_table_lineage_ids_via_service(
    service: Any,
    table_name: str,
) -> tuple[list[str], list[str]]:
    """Fetch upstream/downstream table IDs through LineageService (request-cache aware)."""
    upstream_raw = service._get_upstream_for_table(None, table_name)
    downstream_raw = service._get_downstream_for_table(None, table_name)
    upstream = [str(u["id"]) for u in upstream_raw if u.get("type") == "table" and u.get("id")]
    downstream = [str(d["id"]) for d in downstream_raw if d.get("type") == "table" and d.get("id")]
    return list(dict.fromkeys(upstream)), list(dict.fromkeys(downstream))


def extract_uc_table_lineage_ids(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
) -> tuple[list[str], list[str]]:
    creds = _load_databricks_creds(datasource, connection_id)
    with sql.connect(
        server_hostname=creds["host"],
        http_path=creds["http_path"],
        access_token=creds["token"],
    ) as conn:
        with conn.cursor() as cur:
            upstream = fetch_upstream_table_ids(cur, table_name)
            downstream = fetch_downstream_table_ids(cur, table_name)
    return list(dict.fromkeys(upstream)), list(dict.fromkeys(downstream))
