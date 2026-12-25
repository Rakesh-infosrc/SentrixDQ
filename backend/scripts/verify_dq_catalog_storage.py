"""Verify where a provisioned DQ catalog stores its Delta tables.

Usage (from backend/):
  python scripts/verify_dq_catalog_storage.py --connection-id YOUR_CONNECTION_UUID

Reads connection metadata from bootstrap JSON and credentials from the encrypted
secret store. Prints catalog Storage Root and a sample table Location.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.databricks.storage_validation_service import (  # noqa: E402
    confirm_provisioned_catalog_storage,
    read_catalog_storage_root,
    read_table_storage_location,
    resolve_s3_root_for_connection,
)
from app.services.platform.store_factory import get_connections_store, get_secret_store  # noqa: E402
from app.providers.databricks.sql_client import DatabricksSqlClient  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify DQ catalog storage location")
    parser.add_argument("--connection-id", required=True)
    parser.add_argument("--datasource", default="databricks")
    args = parser.parse_args()

    conn = get_connections_store().get_connection(args.datasource, args.connection_id)
    if not conn:
        print(f"Connection not found: {args.connection_id}")
        return 2

    creds = get_secret_store().load_secret(args.datasource, args.connection_id) or {}
    if not creds:
        print("No saved credentials for this connection.")
        return 2

    catalog = str(conn.get("catalog_name") or "")
    s3_root = resolve_s3_root_for_connection(conn)
    print(json.dumps({"connection": conn.get("connection_name"), "catalog": catalog, "s3_root": s3_root}, indent=2))

    host = creds.get("server_hostname") or creds.get("host")
    client = DatabricksSqlClient(
        server_hostname=str(host or ""),
        http_path=str(creds.get("http_path") or ""),
        access_token=str(creds.get("access_token") or creds.get("token") or ""),
    )

    if not catalog:
        print("No catalog_name on connection — run Verify & provision backend first.")
        return 1

    root = read_catalog_storage_root(client, catalog)
    print(f"\nCatalog storage root: {root or '(not found)'}")

    table_loc: str | None = None
    try:
        table_loc = read_table_storage_location(client, catalog, "control", "connections")
        print(f"Sample table control.connections location: {table_loc or '(not found)'}")
    except Exception as exc:
        print(f"Sample table control.connections: not found ({exc})")

    if s3_root:
        confirm = confirm_provisioned_catalog_storage(
            creds,
            catalog_name=catalog,
            expected_s3_root=s3_root,
        )
        print(f"\nCustom S3 check: {'PASS' if confirm.get('ok') else 'FAIL'}")
        print(confirm.get("message") or "")
        return 0 if confirm.get("ok") else 1

    if root and str(root).lower().startswith("s3://"):
        print("\nNo custom s3_root on connection; catalog uses workspace-managed S3.")
    else:
        print("\nNo custom s3_root; catalog uses Databricks default managed storage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
