#!/usr/bin/env python3
"""Dry-run Asset Catalog data paths (no HTTP). Run from backend/: python scripts/dry_run_catalog_ui.py"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONN_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE = "workspace.synthetic_data.user_journey_table"


def _section(title: str) -> None:
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def main() -> int:
    from app.core.config import get_settings

    settings = get_settings()
    env = settings.environment.value

    _section("1. Runtime settings")
    print(f"  ENVIRONMENT={env}")
    print(f"  CATALOG_READ_MODE={getattr(settings, 'catalog_read_mode', '?')}")
    print(f"  DQ_METADATA_CACHE_ENABLED={getattr(settings, 'dq_metadata_cache_enabled', '?')}")
    print(f"  auth_bypass_enabled={settings.auth_bypass_enabled}")

    _section("2. Configured tables (Delta /tables/databricks/list)")
    from app.services.platform.store_factory import get_config_store

    t0 = time.perf_counter()
    items = get_config_store().list_tables(env, "databricks")
    elapsed = (time.perf_counter() - t0) * 1000
    print(f"  count={len(items)}  elapsed_ms={elapsed:.0f}")
    journey = [i for i in items if (i.get("table_name") or "") == TABLE]
    if journey:
        cfg = journey[0].get("config_json") or {}
        rules = cfg.get("rules") or []
        print(f"  user_journey_table: connection_id={cfg.get('connection_id')} rules={len(rules)}")
    else:
        print(f"  user_journey_table: NOT in configured list")
        for row in items[:8]:
            print(f"    - {row.get('table_name')}")

    _section("3. Catalog inventory (GET catalog/databricks/.../tables)")
    try:
        from app.api.routes_catalog import list_catalog_tables
        from app.core.dependencies import _demo_bypass_user

        user = _demo_bypass_user()
        t0 = time.perf_counter()
        inv = list_catalog_tables(
            CONN_ID,
            datasource="databricks",
            include_configured=True,
            current_user=user,
        )
        elapsed = (time.perf_counter() - t0) * 1000
        tables = inv.get("tables") or []
        print(f"  count={inv.get('count', len(tables))}  elapsed_ms={elapsed:.0f}")
        print(f"  source={inv.get('source')}  stale={inv.get('stale')}")
        names = [t.get("qualified_name") or t.get("table_name") for t in tables[:12]]
        for n in names:
            print(f"    - {n}")
        if not any(TABLE in str(n) for n in names):
            print(f"  user_journey_table: NOT in inventory response")
    except Exception as e:
        print(f"  ERROR: {e}")

    _section("4. Rules endpoint path")
    try:
        from app.api.routes_rules import list_rules
        from app.domain.models import DatasourceType
        from app.core.dependencies import _demo_bypass_user

        user = _demo_bypass_user()
        t0 = time.perf_counter()
        rules_resp = list_rules(DatasourceType.databricks, TABLE, connection_id=CONN_ID, current_user=user)
        elapsed = (time.perf_counter() - t0) * 1000
        rules = rules_resp.get("rules") or []
        print(f"  rules_count={len(rules)}  elapsed_ms={elapsed:.0f}")
        if not rules:
            print(f"  detail={json.dumps({k: rules_resp.get(k) for k in ('table_name', 'datasource', 'connection_id', 'error') if rules_resp.get(k)}, default=str)}")
    except Exception as e:
        print(f"  ERROR: {type(e).__name__}: {e}")

    _section("5. Table config direct lookup")
    try:
        item = get_config_store().get_table_config(env, "databricks", TABLE, connection_id=CONN_ID)
        if item:
            cfg = item.get("config_json") or {}
            print(f"  found=True connection_id={cfg.get('connection_id')} rules={len(cfg.get('rules') or [])}")
        else:
            item2 = get_config_store().get_table_config(env, "databricks", TABLE)
            print(f"  found_with_conn={bool(item)} found_without_conn={bool(item2)}")
    except Exception as e:
        print(f"  ERROR: {e}")

    _section("6. Connection record")
    from app.services.platform.store_factory import get_connections_store

    conn = get_connections_store().get_connection("databricks", CONN_ID)
    if conn:
        print(f"  name={conn.get('connection_name')} inventory_table_count={conn.get('inventory_table_count')}")
        print(f"  catalog_scan_status={conn.get('catalog_scan_status')}")
    else:
        print("  connection NOT found")

    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
