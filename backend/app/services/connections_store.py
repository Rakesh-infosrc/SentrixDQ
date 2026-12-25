"""
Connection metadata and scope store (file-based).
Credentials are stored by the active platform secret provider keyed by connection_id.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

_CONNECTIONS_FILE = Path(__file__).resolve().parents[1] / "data" / "connections.json"


def _ensure_file() -> None:
    _CONNECTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not _CONNECTIONS_FILE.exists():
        _CONNECTIONS_FILE.write_text("{}", encoding="utf-8")


def _read_all() -> dict[str, Any]:
    _ensure_file()
    raw = _CONNECTIONS_FILE.read_text(encoding="utf-8")
    return json.loads(raw) if raw.strip() else {}


def _write_all(data: dict[str, Any]) -> None:
    _ensure_file()
    _CONNECTIONS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_connections(datasource: str) -> list[dict[str, Any]]:
    """List all connections for a datasource."""
    data = _read_all()
    conns = data.get("connections", [])
    return [c for c in conns if c.get("datasource") == datasource]


def list_all_connections() -> list[dict[str, Any]]:
    """List all connections across all datasources (for admin/script use)."""
    data = _read_all()
    return list(data.get("connections", []))


def get_connection(datasource: str, connection_id: str) -> dict[str, Any] | None:
    """Get a single connection by id."""
    data = _read_all()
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
    """Create a new connection. Returns the created connection with id."""
    _ensure_file()
    data = _read_all()
    conns = data.setdefault("connections", [])
    existing_names = {c.get("connection_name") for c in conns if c.get("datasource") == datasource}
    if connection_name in existing_names:
        raise ValueError(f"Connection name '{connection_name}' already exists for this datasource.")
    connection_id = str(uuid.uuid4())
    now = _utc_iso()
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
        "test_latency_ms": None,
        "test_error": None,
        "scope_enabled": True,
        "allowed_databases": [],
        "allowed_schemas": [],
        "is_active": False,
        "updated_by": None,
    }
    conns.append(conn)
    _write_all(data)
    return dict(conn)


def _utc_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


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
    """Update connection metadata. Returns updated connection or None if not found."""
    data = _read_all()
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
            conns[i]["updated_at"] = _utc_iso()
            _write_all(data)
            return dict(conns[i])
    return None


def delete_connection(datasource: str, connection_id: str) -> bool:
    """Delete a connection. Returns True if deleted."""
    data = _read_all()
    conns = data.get("connections", [])
    new_list = [c for c in conns if not (c.get("datasource") == datasource and c.get("id") == connection_id)]
    if len(new_list) == len(conns):
        return False
    data["connections"] = new_list
    _write_all(data)
    return True


def update_test_result(
    datasource: str,
    connection_id: str,
    *,
    status: str,
    latency_ms: float | None = None,
    error: str | None = None,
) -> dict[str, Any] | None:
    """Update last test result for a connection."""
    data = _read_all()
    conns = data.get("connections", [])
    for i, c in enumerate(conns):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            conns[i]["last_tested_at"] = _utc_iso()
            conns[i]["test_status"] = status
            conns[i]["test_latency_ms"] = latency_ms
            conns[i]["test_error"] = error
            conns[i]["updated_at"] = _utc_iso()
            _write_all(data)
            return dict(conns[i])
    return None


def get_scope(datasource: str, connection_id: str) -> dict[str, Any] | None:
    """Get scope (allowed databases/schemas) for a connection."""
    conn = get_connection(datasource, connection_id)
    if not conn:
        return None
    return {
        "scope_enabled": conn.get("scope_enabled", True),
        "allowed_databases": conn.get("allowed_databases", []),
        "allowed_schemas": conn.get("allowed_schemas", []),
        "allowed_tables": conn.get("allowed_tables", []),
    }


def save_scope(
    datasource: str,
    connection_id: str,
    *,
    scope_enabled: bool = True,
    allowed_databases: list[str] | None = None,
    allowed_schemas: list[str] | None = None,
    allowed_tables: list[str] | None = None,
) -> dict[str, Any] | None:
    """Save scope for a connection."""
    data = _read_all()
    conns = data.get("connections", [])
    for i, c in enumerate(conns):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            conns[i]["scope_enabled"] = scope_enabled
            if allowed_databases is not None:
                conns[i]["allowed_databases"] = allowed_databases
            if allowed_schemas is not None:
                conns[i]["allowed_schemas"] = allowed_schemas
            if allowed_tables is not None:
                conns[i]["allowed_tables"] = allowed_tables
            conns[i]["updated_at"] = _utc_iso()
            _write_all(data)
            return get_scope(datasource, connection_id)
    return None


def set_active(datasource: str, connection_id: str) -> dict[str, Any] | None:
    """Set this connection as the active default for the datasource. Deactivates others."""
    data = _read_all()
    conns = data.get("connections", [])
    found = False
    for i, c in enumerate(conns):
        if c.get("datasource") == datasource:
            conns[i]["is_active"] = c.get("id") == connection_id
            if c.get("id") == connection_id:
                found = True
    if not found:
        return None
    _write_all(data)
    return get_connection(datasource, connection_id)


def set_inactive(datasource: str, connection_id: str) -> dict[str, Any] | None:
    """Deactivate a connection."""
    data = _read_all()
    conns = data.get("connections", [])
    for i, c in enumerate(conns):
        if c.get("datasource") == datasource and c.get("id") == connection_id:
            conns[i]["is_active"] = False
            conns[i]["updated_at"] = _utc_iso()
            _write_all(data)
            return dict(conns[i])
    return None


def get_active_connection_id(datasource: str) -> str | None:
    """Return the active connection id for the datasource, or None."""
    for c in list_connections(datasource):
        if c.get("is_active"):
            return c.get("id")
    return None
