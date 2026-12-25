"""Delta-backed catalog scan run store for PLATFORM=databricks."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.delta_store import DatabricksDeltaStore


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store() -> DatabricksDeltaStore:
    return DatabricksDeltaStore("catalog", "discovery_runs", key_column="discovery_run_id")


def create_run(
    datasource: str,
    connection_id: str,
    trigger: str = "manual",
) -> dict[str, Any]:
    scan_run_id = str(uuid.uuid4())
    payload = {
        "scan_run_id": scan_run_id,
        "discovery_run_id": scan_run_id,
        "datasource": datasource,
        "connection_id": connection_id,
        "status": "pending",
        "trigger": trigger,
        "started_at": None,
        "finished_at": None,
        "tables_upserted": 0,
        "tables_tombstoned": 0,
        "error_message": None,
    }
    _store().upsert(
        scan_run_id,
        payload,
        typed_values={
            "discovery_run_id": scan_run_id,
            "connection_id": connection_id,
            "status": "pending",
        },
    )
    return payload


def update_run(scan_run_id: str, **fields: Any) -> None:
    store = _store()
    doc = store.get(scan_run_id) or {"scan_run_id": scan_run_id, "discovery_run_id": scan_run_id}
    doc.update(fields)
    store.upsert(
        scan_run_id,
        doc,
        typed_values={
            "discovery_run_id": scan_run_id,
            "connection_id": doc.get("connection_id"),
            "status": doc.get("status"),
            "started_at": doc.get("started_at"),
            "completed_at": doc.get("finished_at"),
        },
    )


def mark_running(scan_run_id: str) -> None:
    update_run(scan_run_id, status="running", started_at=_now_iso())


def mark_finished(
    scan_run_id: str,
    status: str,
    *,
    tables_upserted: int = 0,
    tables_tombstoned: int = 0,
    error_message: str | None = None,
) -> None:
    update_run(
        scan_run_id,
        status=status,
        finished_at=_now_iso(),
        tables_upserted=tables_upserted,
        tables_tombstoned=tables_tombstoned,
        error_message=error_message,
    )


def get_run(scan_run_id: str) -> dict[str, Any] | None:
    doc = _store().get(scan_run_id)
    if not doc:
        return None
    doc["scan_run_id"] = scan_run_id
    return doc
