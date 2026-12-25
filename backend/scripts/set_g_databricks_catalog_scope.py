#!/usr/bin/env python3
"""Narrow G-Databricks discovery scope to workspace.synthetic_data (faster Asset Catalog)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONNECTION_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
DATASOURCE = "databricks"


def main() -> int:
    from app.services.platform.store_factory import get_connections_store

    store = get_connections_store()
    conn = store.get_connection(DATASOURCE, CONNECTION_ID)
    if not conn:
        print(f"Connection not found: {CONNECTION_ID}")
        return 1

    store.save_scope(
        DATASOURCE,
        CONNECTION_ID,
        scope_enabled=True,
        allowed_databases=["workspace"],
        allowed_schemas=["workspace.synthetic_data"],
        allowed_tables=[],
        allowed_dashboards=[],
    )
    print(
        f"Scope updated for {conn.get('connection_name')}: "
        "catalog=workspace, schema=synthetic_data only"
    )
    print("Refresh Asset Catalog — discovery should complete in seconds, not ~60s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
