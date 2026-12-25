from __future__ import annotations

from typing import Any


def _leaf_table_name(raw: str) -> str:
    parts = [p.strip() for p in raw.split(".") if p.strip()]
    return parts[-1] if parts else raw.strip()


def normalize_discovery_row(datasource: str, row: dict[str, Any]) -> dict[str, Any] | None:
    """Map warehouse discovery row to catalog_inventory fields."""
    raw = (row.get("table_name") or row.get("name") or "").strip()
    if not raw:
        return None

    db = (row.get("catalog") or row.get("database") or "").strip()
    sch = (row.get("schema") or "").strip()

    if raw.count(".") >= 2:
        parts = raw.split(".")
        if len(parts) >= 3:
            db, sch, leaf = parts[0], parts[1], parts[-1]
        elif len(parts) == 2:
            sch, leaf = parts[0], parts[1]
            db = db or "default"
        else:
            leaf = parts[-1]
    else:
        leaf = _leaf_table_name(raw)
        if not sch:
            sch = "default"
        if not db:
            db = "default"

    if db and sch:
        qualified = f"{db}.{sch}.{leaf}"
    elif sch:
        qualified = f"{sch}.{leaf}"
    else:
        qualified = leaf

    return {
        "qualified_name": qualified,
        "database": db,
        "schema": sch,
        "table_name": leaf,
        "table_type": str(row.get("table_type") or row.get("type") or "TABLE"),
        "owner": row.get("owner") or row.get("table_owner"),
        "platform_metadata": {
            k: row[k]
            for k in ("catalog", "database", "schema", "name")
            if k in row and row[k] is not None
        },
    }
