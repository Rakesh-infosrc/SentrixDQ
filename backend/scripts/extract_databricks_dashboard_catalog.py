#!/usr/bin/env python
"""
Extract all Databricks Lakeview dashboards for a connection into Delta tables.

Stores dashboard metadata, widgets, KPI types, SQL, and referenced tables in:
  {connection_catalog}.catalog.bi_dashboards
  {connection_catalog}.catalog.bi_dashboard_widgets

Also rebuilds per-table dashboard_lineage index for the Impact tab.

Usage (from backend/):
  python scripts/extract_databricks_dashboard_catalog.py --connection-id YOUR_UUID

Options:
  --no-lineage-index   Skip dashboard_lineage reverse-index writes
  --chunk-size 8       Parallel dashboard fetch batch size
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from dotenv import load_dotenv


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract Databricks dashboards to Delta catalog")
    parser.add_argument("--connection-id", required=True, help="Databricks connection UUID")
    parser.add_argument("--datasource", default="databricks")
    parser.add_argument(
        "--no-lineage-index",
        action="store_true",
        help="Do not rebuild dashboard_lineage per-table index",
    )
    parser.add_argument("--chunk-size", type=int, default=8)
    parser.add_argument("--env-file", type=Path, default=BACKEND_ROOT / ".env")
    args = parser.parse_args()

    load_dotenv(args.env_file)

    from app.services.dashboard.dashboard_catalog_service import (
        extract_dashboard_catalog_for_connection,
    )

    try:
        result = asyncio.run(
            extract_dashboard_catalog_for_connection(
                args.connection_id,
                datasource=args.datasource,
                build_lineage_index=not args.no_lineage_index,
                chunk_size=max(1, args.chunk_size),
            )
        )
    except Exception as exc:
        print(f"Extraction failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    print(
        f"\nDone. {result['dashboards_scanned']} dashboards, "
        f"{result['widgets_stored']} widgets -> {result['tables']['widgets']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
