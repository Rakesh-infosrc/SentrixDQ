#!/usr/bin/env python3
"""List synthetic_data tables and user_session_summary columns."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONNECTION_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"


def main() -> int:
    from app.providers.databricks.connection_registry import sql_client_for_connection

    client = sql_client_for_connection(CONNECTION_ID)
    print("=== TABLES IN workspace.synthetic_data ===")
    for row in client.fetch_all("SHOW TABLES IN workspace.synthetic_data"):
        name = row.get("tableName") or row.get("table_name") or row
        print(name)
    print("\n=== COLUMNS user_session_summary (first 40) ===")
    cols = client.fetch_all("DESCRIBE TABLE workspace.synthetic_data.user_session_summary")
    for c in cols[:40]:
        print(c.get("col_name") or c.get("column_name") or c, c.get("data_type") or "")
    print(f"... total columns: {len(cols)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
