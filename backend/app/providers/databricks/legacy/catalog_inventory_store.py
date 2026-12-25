"""Delta-backed catalog inventory store for PLATFORM=databricks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.delta_store import store_for_connection


def _doc_id(connection_id: str, datasource: str, qualified_name: str) -> str:
    safe_qn = qualified_name.replace("/", "--")
    return f"{connection_id}::{datasource}::{safe_qn}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store(connection_id: str) -> Any:
    return store_for_connection(connection_id, "catalog", "assets", key_column="asset_id")


def upsert_batch(
    env: str,
    datasource: str,
    connection_id: str,
    rows: list[dict[str, Any]],
    scan_run_id: str,
) -> int:
    if not rows:
        return 0
    store = _store(connection_id)
    now = _now_iso()
    written = 0
    for row in rows:
        qn = row["qualified_name"]
        asset_id = _doc_id(connection_id, datasource, qn)
        payload = {
            "id": asset_id,
            "env": env,
            "datasource": datasource,
            "connection_id": connection_id,
            "qualified_name": qn,
            "database": row.get("database") or "",
            "schema": row.get("schema") or "",
            "table_name": row.get("table_name") or "",
            "table_type": row.get("table_type") or "TABLE",
            "owner": row.get("owner"),
            "last_discovered_at": now,
            "last_seen_scan_run_id": scan_run_id,
            "is_active": True,
            "removed_at": None,
            "platform_metadata": row.get("platform_metadata") or {},
        }
        store.upsert(
            asset_id,
            payload,
            typed_values={
                "asset_id": asset_id,
                "connection_id": connection_id,
                "datasource": datasource,
                "table_fqn": qn,
                "asset_type": payload["table_type"],
                "last_discovered_at": now,
            },
        )
        written += 1
    return written


def tombstone_missing(
    connection_id: str,
    datasource: str,
    scan_run_id: str,
    seen_qualified_names: set[str],
) -> int:
    store = _store(connection_id)
    now = _now_iso()
    tombstoned = 0
    for doc_id, doc in store.stream():
        if doc.get("datasource") != datasource:
            continue
        if doc.get("is_active") is False:
            continue
        qn = doc.get("qualified_name") or ""
        if qn in seen_qualified_names:
            continue
        doc["is_active"] = False
        doc["removed_at"] = now
        doc["last_seen_scan_run_id"] = scan_run_id
        store.upsert(doc_id, doc, typed_values={"asset_id": doc_id, "connection_id": connection_id})
        tombstoned += 1
    return tombstoned


def list_by_connection(
    connection_id: str,
    datasource: str | None = None,
    *,
    active_only: bool = True,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    store = _store(connection_id)
    items: list[dict[str, Any]] = []
    for doc_id, doc in store.stream():
        if datasource and doc.get("datasource") != datasource:
            continue
        if active_only and doc.get("is_active") is False:
            continue
        doc["id"] = doc_id
        items.append(doc)
        if len(items) >= limit:
            break
    items.sort(key=lambda x: (x.get("qualified_name") or ""))
    return items


def count_active(connection_id: str, datasource: str | None = None) -> int:
    return len(list_by_connection(connection_id, datasource, active_only=True, limit=10000))


def _discovery_ts_key(ts: Any) -> str:
    if ts is None:
        return ""
    if hasattr(ts, "isoformat"):
        try:
            return ts.isoformat()  # type: ignore[union-attr]
        except Exception:
            pass
    return str(ts)


def get_connection_summary(connection_id: str, datasource: str | None = None) -> dict[str, Any]:
    rows = list_by_connection(connection_id, datasource, active_only=True, limit=10000)
    last_at = None
    last_key = ""
    for row in rows:
        ts = row.get("last_discovered_at")
        if not ts:
            continue
        key = _discovery_ts_key(ts)
        if not last_key or key > last_key:
            last_key = key
            last_at = ts
    return {
        "connection_id": connection_id,
        "datasource": datasource,
        "table_count": len(rows),
        "last_discovered_at": last_at,
    }
