#!/usr/bin/env python3
"""Migrate JSON control-plane data into per-connection Unity Catalog Delta tables."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.providers.databricks.control_plane_store import (  # noqa: E402
    CONNECTIONS_BOOTSTRAP_PATH,
    CONFIGS_BOOTSTRAP_PATH,
    CREDENTIALS_BOOTSTRAP_PATH,
    bootstrap_list_connections,
    bootstrap_list_table_configs,
    bootstrap_load_credentials,
    clear_discovery_cache,
    read_scope_delta,
    write_connection_delta,
    write_schedule_delta,
    write_scope_delta,
    write_table_config_delta,
)
from app.providers.databricks.connection_registry import (  # noqa: E402
    persist_connection_metadata,
    persist_connection_secret_ref,
)
from app.providers.databricks.legacy import schedule_store as legacy_schedules  # noqa: E402


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def migrate_connections(*, dry_run: bool) -> int:
    count = 0
    for doc in bootstrap_list_connections("databricks"):
        cid = str(doc.get("id") or "")
        if not cid:
            continue
        creds = bootstrap_load_credentials("databricks", cid)
        if dry_run:
            print(f"[dry-run] connection {cid} -> {doc.get('catalog_name')}")
            count += 1
            continue
        if creds:
            persist_connection_metadata(
                connection_id=cid,
                connector="databricks",
                metadata=doc,
                credentials=creds,
            )
            persist_connection_secret_ref(
                connection_id=cid,
                connector="databricks",
                credentials=creds,
                catalog=str(doc.get("catalog_name") or "") or None,
            )
        write_connection_delta(doc)
        scope = {
            "scope_enabled": doc.get("scope_enabled", True),
            "allowed_databases": doc.get("allowed_databases") or [],
            "allowed_schemas": doc.get("allowed_schemas") or [],
            "allowed_tables": doc.get("allowed_tables") or [],
            "allowed_dashboards": doc.get("allowed_dashboards") or [],
        }
        catalog = str(doc.get("catalog_name") or "")
        if catalog:
            write_scope_delta(cid, catalog, scope)
        count += 1
    return count


def migrate_table_configs(*, dry_run: bool) -> int:
    count = 0
    for doc in bootstrap_list_table_configs():
        cfg = doc.get("config_json") or {}
        cid = str(cfg.get("connection_id") or "")
        if not cid:
            continue
        if dry_run:
            print(f"[dry-run] table_config {doc.get('doc_id')}")
            count += 1
            continue
        write_table_config_delta(cid, doc)
        count += 1
    return count


def migrate_schedules(*, dry_run: bool) -> int:
    count = 0
    for doc in legacy_schedules.list_schedules():
        ds = str(doc.get("datasource") or "")
        tn = str(doc.get("table_name") or "")
        if not ds or not tn:
            continue
        cid = doc.get("connection_id") or legacy_schedules._resolve_connection_id(ds, tn, doc)
        if not cid:
            continue
        payload = {**doc, "connection_id": cid}
        if dry_run:
            print(f"[dry-run] schedule {ds}/{tn}")
            count += 1
            continue
        write_schedule_delta(str(cid), payload)
        count += 1
    return count


def verify_delta_reads() -> dict[str, int]:
    from app.providers.databricks.legacy import config_store, connections_store

    clear_discovery_cache()
    conns = connections_store.list_connections("databricks")
    configs = config_store.list_tables_by_connection("DEV", None)
    schedules = legacy_schedules.list_schedules()
    return {
        "connections": len(conns),
        "table_configs": len(configs),
        "schedules": len(schedules),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate JSON control plane to Delta")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without writing")
    parser.add_argument("--verify-only", action="store_true", help="Verify Delta reads only")
    args = parser.parse_args()

    if args.verify_only:
        stats = verify_delta_reads()
        print("Delta read verification:", stats)
        return 0

    print("Bootstrap sources:")
    print(f"  connections: {CONNECTIONS_BOOTSTRAP_PATH} ({'exists' if CONNECTIONS_BOOTSTRAP_PATH.exists() else 'missing'})")
    print(f"  table_configs: {CONFIGS_BOOTSTRAP_PATH} ({'exists' if CONFIGS_BOOTSTRAP_PATH.exists() else 'missing'})")
    print(f"  credentials: {CREDENTIALS_BOOTSTRAP_PATH} ({'exists' if CREDENTIALS_BOOTSTRAP_PATH.exists() else 'missing'})")

    n_conn = migrate_connections(dry_run=args.dry_run)
    n_cfg = migrate_table_configs(dry_run=args.dry_run)
    n_sched = migrate_schedules(dry_run=args.dry_run)

    print(f"Migrated connections={n_conn} table_configs={n_cfg} schedules={n_sched}")
    if not args.dry_run:
        clear_discovery_cache()
        print("Post-migration read check:", verify_delta_reads())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
