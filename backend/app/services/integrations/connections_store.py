"""
Connection metadata and scope store (file-based for POC).
Stores connection list and scope per connection; credentials live in the active platform secret provider.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_CONNECTIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "connections.json"
_lock = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_raw() -> dict[str, Any]:
    with _lock:
        if not _CONNECTIONS_PATH.exists():
            return {"connections": [], "active_by_datasource_env": {}}
        try:
            data = json.loads(_CONNECTIONS_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {"connections": [], "active_by_datasource_env": {}}
        except Exception:
            return {"connections": [], "active_by_datasource_env": {}}


def _save_raw(data: dict[str, Any]) -> None:
    _CONNECTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        _CONNECTIONS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_connections(datasource: str) -> list[dict[str, Any]]:
    data = _load_raw()
    conns = [c for c in data.get("connections", []) if c.get("datasource") == datasource]
    return sorted(conns, key=lambda x: (x.get("connection_name", ""), x.get("environment", "")))


def get_connection(datasource: str, connection_id: str) -> dict[str, Any] | None:
    data = _load_raw()
    for c in data.get("connections", []):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            return dict(c)
    return None


def create_connection(
    datasource: str,
    *,
    connection_name: str,
    environment: str,
    region: str | None = None,
    description: str | None = None,
    owner_team: str | None = None,
) -> dict[str, Any]:
    data = _load_raw()
    conns = data.get("connections", [])
    names = {c.get("connection_name") for c in conns if c.get("datasource") == datasource}
    if connection_name in names:
        raise ValueError(f"Connection name '{connection_name}' already exists for this datasource.")
    connection_id = str(uuid.uuid4())
    now = _utc_now()
    conn = {
        "id": connection_id,
        "datasource": datasource,
        "connection_name": connection_name,
        "environment": environment,
        "region": region,
        "description": description,
        "owner_team": owner_team,
        "created_at": now,
        "updated_at": now,
        "last_tested_at": None,
        "test_status": "not_tested",
        "test_message": None,
        "test_latency_ms": None,
        "scope_enabled": True,
        "allowed_databases": [],
        "allowed_schemas": [],
        "is_active": False,
    }
    conns.append(conn)
    data["connections"] = conns
    _save_raw(data)
    return conn


def update_connection(
    datasource: str,
    connection_id: str,
    *,
    connection_name: str | None = None,
    environment: str | None = None,
    region: str | None = None,
    description: str | None = None,
    owner_team: str | None = None,
) -> dict[str, Any] | None:
    data = _load_raw()
    conns = data.get("connections", [])
    for i, c in enumerate(conns):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            if connection_name is not None:
                conns[i]["connection_name"] = connection_name
            if environment is not None:
                conns[i]["environment"] = environment
            if region is not None:
                conns[i]["region"] = region
            if description is not None:
                conns[i]["description"] = description
            if owner_team is not None:
                conns[i]["owner_team"] = owner_team
            conns[i]["updated_at"] = _utc_now()
            data["connections"] = conns
            _save_raw(data)
            return conns[i]
    return None


def delete_connection(datasource: str, connection_id: str) -> bool:
    data = _load_raw()
    conns = [c for c in data.get("connections", []) if not (c.get("datasource") == datasource and c.get("id") == connection_id)]
    if len(conns) == len(data.get("connections", [])):
        return False
    data["connections"] = conns
    active = data.get("active_by_datasource_env", {})
    key = f"{datasource}:{connection_id}"
    for k in list(active.keys()):
        if active[k] == connection_id:
            del active[k]
    data["active_by_datasource_env"] = active
    _save_raw(data)
    return True


def update_test_result(
    datasource: str,
    connection_id: str,
    status: str,
    error: str | None = None,
    latency_ms: float | None = None,
) -> None:
    data = _load_raw()
    for c in data.get("connections", []):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            c["last_tested_at"] = _utc_now()
            c["test_status"] = status
            c["test_error"] = error
            c["test_latency_ms"] = latency_ms
            c["updated_at"] = _utc_now()
            _save_raw(data)
            return


def save_scope(
    datasource: str,
    connection_id: str,
    *,
    scope_enabled: bool = True,
    allowed_databases: list[str] | None = None,
    allowed_schemas: list[str] | None = None,
    allowed_tables: list[str] | None = None,
) -> dict[str, Any] | None:
    data = _load_raw()
    for c in data.get("connections", []):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            c["scope_enabled"] = scope_enabled
            if allowed_databases is not None:
                c["allowed_databases"] = allowed_databases
            if allowed_schemas is not None:
                c["allowed_schemas"] = allowed_schemas
            if allowed_tables is not None:
                c["allowed_tables"] = allowed_tables
            c["updated_at"] = _utc_now()
            _save_raw(data)
            return c
    return None


def get_scope(datasource: str, connection_id: str) -> dict[str, Any] | None:
    conn = get_connection(datasource, connection_id)
    if not conn:
        return None
    return {
        "scope_enabled": conn.get("scope_enabled", True),
        "allowed_databases": conn.get("allowed_databases", []),
        "allowed_schemas": conn.get("allowed_schemas", []),
        "allowed_tables": conn.get("allowed_tables", []),
    }


def set_active_connection(datasource: str, environment: str, connection_id: str | None) -> None:
    data = _load_raw()
    active = data.get("active_by_datasource_env", {})
    key = f"{datasource}:{environment}"
    if connection_id:
        active[key] = connection_id
        for c in data.get("connections", []):
            c["is_active"] = (
                c.get("datasource") == datasource
                and c.get("environment") == environment
                and c.get("id") == connection_id
            )
    else:
        active.pop(key, None)
        for c in data.get("connections", []):
            if c.get("datasource") == datasource and c.get("environment") == environment:
                c["is_active"] = False
    data["active_by_datasource_env"] = active
    data["connections"] = data.get("connections", [])
    _save_raw(data)


def get_active_connection_id(datasource: str, environment: str) -> str | None:
    data = _load_raw()
    return data.get("active_by_datasource_env", {}).get(f"{datasource}:{environment}")
