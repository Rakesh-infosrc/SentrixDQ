"""
BI tool integrations (separate from warehouse connections).

Datasource keys: bi_databricks_dashboards, bi_looker, bi_looker_studio, bi_powerbi, bi_tableau
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def _coerce_http_path_for_bi(raw: str) -> str:
    hp = (raw or "").strip()
    if not hp:
        return ""
    if hp.startswith("http://") or hp.startswith("https://"):
        return ""
    if hp.startswith("/sql/"):
        return hp
    if re.fullmatch(r"[\w-]+", hp):
        return f"/sql/1.0/warehouses/{hp}"
    if hp.startswith("warehouses/"):
        return f"/sql/1.0/{hp}"
    return hp


BI_DATASOURCES = frozenset(
    {
        "bi_databricks_dashboards",
        "bi_looker",
        "bi_looker_studio",
        "bi_powerbi",
        "bi_tableau",
    }
)


def is_bi_datasource(datasource: str) -> bool:
    return (datasource or "").strip().lower() in BI_DATASOURCES


def normalize_bi_credentials(datasource: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Pass-through normalize for BI secrets; shape Databricks BI fields for SQL lineage."""
    p = dict(payload or {})
    ds = (datasource or "").strip().lower()
    if ds == "bi_databricks_dashboards":
        from app.services.integrations.databricks import normalize_databricks_payload

        shaped = normalize_databricks_payload(
            {
                "host": p.get("host") or p.get("server_hostname"),
                "token": p.get("token") or p.get("access_token"),
                "http_path": _coerce_http_path_for_bi(
                    str(
                        p.get("http_path")
                        or p.get("cluster")
                        or p.get("warehouse_http_path")
                        or p.get("sql_warehouse_http_path")
                        or ""
                    )
                ),
            }
        )
        if shaped.get("server_hostname"):
            host = shaped["server_hostname"]
            p["host"] = host
            p["server_hostname"] = host
        if shaped.get("access_token"):
            p["token"] = shaped["access_token"]
            p["access_token"] = shaped["access_token"]
        if shaped.get("http_path"):
            p["http_path"] = shaped["http_path"]
    return p


async def run_bi_connection_test(datasource: str, payload: dict[str, Any]) -> dict[str, Any]:
    ds = (datasource or "").strip().lower()
    if ds == "bi_databricks_dashboards":
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector

        host = (payload.get("host") or payload.get("server_hostname") or "").strip()
        token = (payload.get("token") or payload.get("access_token") or "").strip()
        if not host or not token:
            return {
                "status": "failed",
                "message": "Workspace URL/host and personal access token are required.",
                "latency_ms": None,
            }
        try:
            conn = DatabricksLakeviewConnector(host, token)
            boards = await conn.fetch_dashboards()
            n = len(boards or [])
            if n == 0:
                return {
                    "status": "failed",
                    "message": (
                        "Databricks API reachable but no Lakeview dashboards returned. "
                        "Check token has Lakeview/dashboard permissions."
                    ),
                    "latency_ms": None,
                }
            return {
                "status": "success",
                "message": f"Connected. Found {n} Lakeview dashboard(s).",
                "latency_ms": None,
            }
        except Exception as e:
            logger.warning("Lakeview test failed: %s", e)
            return {
                "status": "failed",
                "message": f"Lakeview connection failed: {e}",
                "latency_ms": None,
            }

    if ds == "bi_looker":
        from app.services.bi_connectors.looker_connector import LookerConnector

        base = (payload.get("looker_base_url") or payload.get("base_url") or "").strip()
        cid = (payload.get("looker_client_id") or payload.get("client_id") or "").strip()
        secret = (payload.get("looker_client_secret") or payload.get("client_secret") or "").strip()
        if not base or not cid or not secret:
            return {"status": "failed", "message": "Looker base URL, client ID, and client secret are required."}
        lk = LookerConnector(base, cid, secret)
        await lk._authenticate()
        boards = await lk.fetch_dashboards()
        return {
            "status": "success",
            "message": f"Looker connected. Found {len(boards)} dashboard(s).",
            "latency_ms": None,
        }

    if ds == "bi_looker_studio":
        from app.services.looker_studio_oauth import studio_oauth_status

        st = studio_oauth_status(payload)
        if not st.get("connected"):
            return {
                "status": "failed",
                "message": "Complete Connect with Google or paste a refresh token.",
            }
        from app.services.bi_connectors.looker_studio_connector import LookerStudioConnector

        connector = LookerStudioConnector(
            oauth_client_id=payload.get("looker_studio_oauth_client_id") or "",
            oauth_client_secret=payload.get("looker_studio_oauth_client_secret") or "",
            refresh_token=payload.get("looker_studio_refresh_token") or "",
            bi_creds=payload,
        )
        boards, err = await connector.fetch_dashboards()
        if err:
            return {"status": "failed", "message": err}
        return {
            "status": "success",
            "message": f"Looker Studio connected. Found {len(boards)} report(s).",
            "latency_ms": None,
        }

    if ds == "bi_powerbi":
        from app.services.bi_connectors.powerbi_connector import PowerBiConnector

        return await PowerBiConnector(payload).test_connection()

    if ds == "bi_tableau":
        if not _has_minimal_bi_stub_creds(ds, payload):
            return {"status": "failed", "message": "Enter required credentials first."}
        return {
            "status": "success",
            "message": "Credentials saved. Dashboard discovery for Tableau is coming soon.",
            "latency_ms": None,
        }

    return {"status": "failed", "message": f"Unknown BI datasource: {datasource}"}


def _has_minimal_bi_stub_creds(ds: str, payload: dict[str, Any]) -> bool:
    if ds == "bi_powerbi":
        return bool(
            (payload.get("powerbi_tenant_id") or "").strip()
            and (payload.get("powerbi_client_id") or "").strip()
            and (payload.get("powerbi_client_secret") or "").strip()
        )
    if ds == "bi_tableau":
        return bool(
            (payload.get("tableau_server_url") or "").strip()
            and (payload.get("tableau_pat_name") or "").strip()
            and (payload.get("tableau_pat_secret") or "").strip()
        )
    return False


async def fetch_bi_dashboards(datasource: str, creds: dict[str, Any]) -> tuple[list[dict[str, str]], str | None]:
    """Return (dashboards, error_message)."""
    ds = (datasource or "").strip().lower()

    if ds == "bi_databricks_dashboards":
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector

        host = creds.get("host") or creds.get("server_hostname") or ""
        token = creds.get("token") or creds.get("access_token") or ""
        try:
            conn = DatabricksLakeviewConnector(host, token)
            boards = await conn.fetch_dashboards()
            return [_board_item(b) for b in boards or []], None
        except Exception as e:
            return [], str(e)

    if ds == "bi_looker":
        from app.services.bi_connectors.looker_connector import LookerConnector

        lk = LookerConnector(
            creds.get("looker_base_url") or creds.get("base_url") or "",
            creds.get("looker_client_id") or creds.get("client_id") or "",
            creds.get("looker_client_secret") or creds.get("client_secret") or "",
        )
        try:
            boards = await lk.fetch_dashboards()
            return [_board_item(b, prefix="looker") for b in boards or []], None
        except Exception as e:
            return [], str(e)

    if ds == "bi_looker_studio":
        from app.services.bi_connectors.looker_studio_connector import LookerStudioConnector

        st = LookerStudioConnector(
            oauth_client_id=creds.get("looker_studio_oauth_client_id") or "",
            oauth_client_secret=creds.get("looker_studio_oauth_client_secret") or "",
            refresh_token=creds.get("looker_studio_refresh_token") or "",
            bi_creds=creds,
        )
        boards, err = await st.fetch_dashboards()
        if err:
            return [], err
        return [_board_item(b, prefix="studio") for b in boards or []], None

    if ds == "bi_powerbi":
        from app.services.bi_connectors.powerbi_connector import PowerBiConnector

        try:
            pbi = PowerBiConnector(creds)
            boards = await pbi.fetch_dashboards()
            return [_board_item(b) for b in boards or []], None
        except Exception as e:
            return [], str(e)

    if ds == "bi_tableau":
        return [], "Dashboard listing is not implemented yet for Tableau."

    return [], f"Unsupported BI datasource: {datasource}"


def filter_boards_by_connection_scope(
    conn: dict[str, Any] | None,
    boards: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Restrict dashboard lists to ``allowed_dashboards`` saved on the connection.

    When the user configured dashboard scope in Integrations, only matching
    dashboards are returned (strict — no fail-open to the full list).
    """
    if not conn or not boards:
        return boards or []

    allowed_raw = conn.get("allowed_dashboards") or []
    if not isinstance(allowed_raw, list) or len(allowed_raw) == 0:
        return boards

    allowed = {str(a).strip().lower() for a in allowed_raw if str(a).strip()}
    if not allowed:
        return boards

    def _board_keys(board: dict[str, Any]) -> set[str]:
        keys: set[str] = set()
        for field in ("id", "value", "dashboard_id", "title", "label", "name"):
            raw = board.get(field)
            if raw is None:
                continue
            s = str(raw).strip().lower()
            if not s:
                continue
            keys.add(s)
            if ":" in s:
                keys.add(s.split(":", 1)[-1])
        return keys

    return [b for b in boards if _board_keys(b) & allowed]


def _board_item(b: dict[str, Any], prefix: str | None = None) -> dict[str, str]:
    raw_id = str(b.get("id") or b.get("value") or "")
    title = str(b.get("title") or b.get("label") or raw_id)
    value = f"{prefix}:{raw_id}" if prefix and raw_id and ":" not in raw_id else raw_id
    return {"title": title, "id": value, "label": title, "value": value}
