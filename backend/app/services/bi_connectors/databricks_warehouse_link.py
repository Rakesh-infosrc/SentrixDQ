"""Resolve Databricks warehouse credentials for BI (Lakeview) lineage queries."""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlparse

from app.services.integrations.databricks import normalize_databricks_payload

logger = logging.getLogger(__name__)

_LINEAGE_UNAVAILABLE_MSG = (
    "Databricks lineage requires SQL warehouse access. On Integrations → BI Tools → Databricks Dashboards, "
    "open your connection → Step 1 → enter HTTP Path (from SQL Warehouses → Connection details, e.g. "
    "/sql/1.0/warehouses/…) → click Save, then Test. Or add a matching connection under "
    "Integrations → Data Warehouses → Databricks (same workspace URL)."
)


def normalize_databricks_host(host: str | None) -> str:
    h = (host or "").strip().lower().rstrip("/")
    if "://" in h:
        parsed = urlparse(h if "://" in h else f"https://{h}")
        h = (parsed.netloc or parsed.path or "").lower().rstrip("/")
    if h.startswith("https://"):
        h = h[8:]
    elif h.startswith("http://"):
        h = h[7:]
    return h


def _workspace_key(host: str | None) -> str:
    """First label of hostname (adb-… workspace id) for fuzzy match."""
    h = normalize_databricks_host(host)
    if not h:
        return ""
    return h.split(".", 1)[0]


def _hosts_match(bi_host: str, wh_host: str) -> bool:
    a = normalize_databricks_host(bi_host)
    b = normalize_databricks_host(wh_host)
    if not a or not b:
        return False
    if a == b:
        return True
    if a.endswith(b) or b.endswith(a):
        return True
    ak = _workspace_key(a)
    bk = _workspace_key(b)
    return bool(ak and bk and ak == bk)


def _coerce_http_path(raw: str | None) -> str:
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


def _shape_bi_creds(bi_creds: dict[str, Any]) -> dict[str, Any]:
    http_raw = (
        bi_creds.get("http_path")
        or bi_creds.get("cluster")
        or bi_creds.get("warehouse_http_path")
        or bi_creds.get("sql_warehouse_http_path")
    )
    normalized = normalize_databricks_payload(
        {
            "host": bi_creds.get("host") or bi_creds.get("server_hostname"),
            "token": bi_creds.get("token") or bi_creds.get("access_token"),
            "http_path": _coerce_http_path(str(http_raw) if http_raw else ""),
        }
    )
    out = dict(bi_creds)
    if normalized.get("server_hostname"):
        out["host"] = normalized["server_hostname"]
        out["server_hostname"] = normalized["server_hostname"]
    if normalized.get("access_token"):
        out["token"] = normalized["access_token"]
        out["access_token"] = normalized["access_token"]
    if normalized.get("http_path"):
        out["http_path"] = normalized["http_path"]
    return out


@dataclass
class DatabricksLineageResolution:
    lineage_datasource: str
    lineage_connection_id: str
    source: str
    error: str | None = None
    warning: str | None = None
    credential_hints: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if v is not None and v != {}}
        return out


def _explicit_warehouse_link(bi_creds: dict[str, Any]) -> tuple[str, str] | None:
    explicit_ds = (bi_creds.get("linked_warehouse_datasource") or "").strip().lower()
    explicit_cid = (bi_creds.get("linked_warehouse_connection_id") or "").strip()
    if explicit_ds in ("databricks", "dbx", "") and explicit_cid:
        return explicit_cid, "databricks"
    linked = (bi_creds.get("linked_databricks_connection_id") or "").strip()
    if linked:
        return linked, "databricks"
    return None


def _bi_has_sql_warehouse(bi_creds: dict[str, Any]) -> bool:
    shaped = _shape_bi_creds(bi_creds)
    return bool(shaped.get("http_path") and (shaped.get("host") or shaped.get("server_hostname")))


def _credential_hints(bi_creds: dict[str, Any], *, warehouses_scanned: int, host_matches: int) -> dict[str, Any]:
    shaped = _shape_bi_creds(bi_creds)
    hp = str(shaped.get("http_path") or "")
    return {
        "has_host": bool(shaped.get("host") or shaped.get("server_hostname")),
        "has_http_path": bool(hp),
        "http_path_stored": hp[:20] + "…" if len(hp) > 20 else hp,
        "warehouse_connections_scanned": warehouses_scanned,
        "host_match_candidates": host_matches,
    }


def _find_warehouse_by_host(bi_host: str) -> tuple[str, str, str] | None:
    """Return (connection_id, connection_name, warning) for a warehouse on the same workspace."""
    from app.services.platform.store_factory import get_connections_store, get_secret_store

    store = get_connections_store()
    secrets = get_secret_store()
    candidates: list[tuple[int, str, str]] = []
    warehouses_scanned = 0

    for conn in store.list_connections("databricks"):
        cid = str(conn.get("id") or "").strip()
        if not cid:
            continue
        warehouses_scanned += 1
        wh_creds = secrets.load_secret("databricks", cid) or {}
        wh_norm = normalize_databricks_payload(wh_creds)
        hp = _coerce_http_path(str(wh_norm.get("http_path") or ""))
        if hp:
            wh_norm["http_path"] = hp
        if not wh_norm.get("http_path") or not wh_norm.get("server_hostname"):
            continue
        wh_host = wh_norm.get("server_hostname") or ""
        if not _hosts_match(bi_host, wh_host):
            continue
        score = 0
        if conn.get("test_status") == "connected":
            score += 2
        elif conn.get("test_status") != "failed":
            score += 1
        if conn.get("is_active") is not False:
            score += 1
        candidates.append((score, cid, str(conn.get("connection_name") or cid)))

    if not candidates:
        logger.info(
            "[lineage] no warehouse host match for %s (scanned %s databricks connections)",
            bi_host,
            warehouses_scanned,
        )
        return None
    candidates.sort(key=lambda x: (-x[0], x[2]))
    _score, cid, name = candidates[0]
    warning = f"Using warehouse connection '{name}' for lineage (matched workspace host)."
    return cid, name, warning


def _find_singleton_warehouse() -> tuple[str, str, str] | None:
    """Last resort: exactly one Databricks warehouse connection with SQL path configured."""
    from app.services.platform.store_factory import get_connections_store, get_secret_store

    store = get_connections_store()
    secrets = get_secret_store()
    viable: list[tuple[str, str]] = []

    for conn in store.list_connections("databricks"):
        cid = str(conn.get("id") or "").strip()
        if not cid:
            continue
        wh_creds = secrets.load_secret("databricks", cid) or {}
        wh_norm = normalize_databricks_payload(wh_creds)
        hp = _coerce_http_path(str(wh_norm.get("http_path") or ""))
        if hp and wh_norm.get("server_hostname"):
            viable.append((cid, str(conn.get("connection_name") or cid)))

    if len(viable) != 1:
        return None
    cid, name = viable[0]
    warning = (
        f"Using warehouse connection '{name}' for lineage (only Databricks warehouse with SQL path in this environment)."
    )
    return cid, name, warning


def resolve_databricks_lineage_connection(
    *,
    bi_creds: dict[str, Any],
    bi_connection_id: str,
    datasource: str = "bi_databricks_dashboards",
) -> DatabricksLineageResolution:
    """
    Pick the connection used for Unity Catalog lineage when KPI runs on BI Databricks.

    Priority: explicit link → BI http_path → warehouse host match → singleton warehouse → unavailable.
    """
    cid = (bi_connection_id or "").strip()
    shaped = _shape_bi_creds(bi_creds)

    if not cid:
        return DatabricksLineageResolution(
            lineage_datasource=datasource,
            lineage_connection_id="",
            source="unavailable",
            error=_LINEAGE_UNAVAILABLE_MSG,
            credential_hints=_credential_hints(shaped, warehouses_scanned=0, host_matches=0),
        )

    explicit = _explicit_warehouse_link(shaped)
    if explicit:
        wh_cid, wh_ds = explicit
        return DatabricksLineageResolution(
            lineage_datasource=wh_ds,
            lineage_connection_id=wh_cid,
            source="explicit_link",
            credential_hints=_credential_hints(shaped, warehouses_scanned=0, host_matches=0),
        )

    if _bi_has_sql_warehouse(shaped):
        return DatabricksLineageResolution(
            lineage_datasource=datasource,
            lineage_connection_id=cid,
            source="bi_http_path",
            credential_hints=_credential_hints(shaped, warehouses_scanned=0, host_matches=0),
        )

    bi_host = normalize_databricks_host(shaped.get("host") or shaped.get("server_hostname"))
    host_matches = 0
    if bi_host:
        matched = _find_warehouse_by_host(bi_host)
        if matched:
            wh_cid, _name, warning = matched
            return DatabricksLineageResolution(
                lineage_datasource="databricks",
                lineage_connection_id=wh_cid,
                source="host_match",
                warning=warning,
                credential_hints=_credential_hints(shaped, warehouses_scanned=1, host_matches=1),
            )

    singleton = _find_singleton_warehouse()
    if singleton:
        wh_cid, _name, warning = singleton
        return DatabricksLineageResolution(
            lineage_datasource="databricks",
            lineage_connection_id=wh_cid,
            source="singleton_warehouse",
            warning=warning,
            credential_hints=_credential_hints(shaped, warehouses_scanned=1, host_matches=0),
        )

    from app.services.platform.store_factory import get_connections_store

    wh_count = len(get_connections_store().list_connections("databricks"))
    hints = _credential_hints(shaped, warehouses_scanned=wh_count, host_matches=host_matches)
    detail = _LINEAGE_UNAVAILABLE_MSG
    if not hints.get("has_http_path") and wh_count == 0:
        detail += " No Databricks warehouse connection found — add one under Data Warehouses."
    elif not hints.get("has_http_path"):
        detail += (
            f" Saved BI credentials have no HTTP path (scanned {wh_count} warehouse connection(s)). "
            "Re-open Integrations, enter HTTP Path, click Save, then Test."
        )

    return DatabricksLineageResolution(
        lineage_datasource=datasource,
        lineage_connection_id=cid,
        source="unavailable",
        error=detail,
        credential_hints=hints,
    )


def empty_lineage_graph(table_name: str, resolution: DatabricksLineageResolution) -> dict[str, Any]:
    out: dict[str, Any] = {
        "nodes": [],
        "edges": [],
        "target": table_name,
        "lineage_status": "unavailable",
    }
    if resolution.error:
        out["error"] = resolution.error
    if resolution.warning:
        out["warning"] = resolution.warning
    out["lineage_execution"] = resolution.to_dict()
    return out
