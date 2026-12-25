from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.services.catalog.scoped_discovery_service import discover_tables_for_connection
from app.services.catalog.normalize import normalize_discovery_row
from app.services.platform.catalog_stores import get_catalog_inventory_store, get_catalog_scan_run_store
from app.services.platform.store_factory import get_connections_store, get_secret_store

logger = logging.getLogger(__name__)

inventory_store = get_catalog_inventory_store()
scan_run_store = get_catalog_scan_run_store()


def _discover_for_connection(
    datasource: str,
    creds: dict[str, Any],
    conn: dict[str, Any],
) -> list[dict[str, Any]]:
    connection_id = str(conn.get("id") or "")
    return discover_tables_for_connection(
        datasource,
        creds,
        conn,
        cache_key=f"{datasource}:{connection_id}",
    )


def run_catalog_scan(
    datasource: str,
    connection_id: str,
    *,
    trigger: str = "manual",
) -> dict[str, Any]:
    """
    Discover tables from warehouse and upsert catalog_inventory.
    Returns scan run summary dict.
    """
    env = get_settings().environment.value
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise ValueError("Connection not found.")
    if conn.get("test_status") != "connected":
        raise ValueError(
            "Connection must be tested successfully before catalog scan."
        )

    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds and datasource != "bigquery":
        raise ValueError("No credentials for connection.")

    run = scan_run_store.create_run(datasource, connection_id, trigger=trigger)
    scan_run_id = run["scan_run_id"]
    scan_run_store.mark_running(scan_run_id)

    try:
        raw_tables = _discover_for_connection(datasource, creds or {}, conn)
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()

        for row in raw_tables:
            mapped = normalize_discovery_row(datasource, row)
            if not mapped:
                continue
            qn = mapped["qualified_name"]
            if qn in seen:
                continue
            seen.add(qn)
            normalized.append(mapped)

        upserted = inventory_store.upsert_batch(
            env, datasource, connection_id, normalized, scan_run_id
        )
        tombstoned = inventory_store.tombstone_missing(
            connection_id, datasource, scan_run_id, seen
        )

        summary = inventory_store.get_connection_summary(connection_id, datasource)
        try:
            get_connections_store().update_catalog_metadata(
                datasource,
                connection_id,
                table_count=summary["table_count"],
                last_discovered_at=summary.get("last_discovered_at"),
                scan_status="idle",
            )
        except AttributeError:
            get_connections_store().update_inventory_count(
                datasource, connection_id, summary["table_count"]
            )

        status = "success" if raw_tables else "partial"
        scan_run_store.mark_finished(
            scan_run_id,
            status,
            tables_upserted=upserted,
            tables_tombstoned=tombstoned,
        )

        return {
            "scan_run_id": scan_run_id,
            "status": status,
            "tables_discovered": len(raw_tables),
            "tables_upserted": upserted,
            "tables_tombstoned": tombstoned,
            "table_count": summary["table_count"],
            "last_discovered_at": summary.get("last_discovered_at"),
        }
    except Exception as e:
        logger.exception("Catalog scan failed for %s/%s", datasource, connection_id)
        scan_run_store.mark_finished(scan_run_id, "failed", error_message=str(e))
        try:
            get_connections_store().update_catalog_metadata(
                datasource,
                connection_id,
                scan_status="failed",
            )
        except AttributeError:
            pass
        raise


def run_catalog_scan_background(
    datasource: str,
    connection_id: str,
    trigger: str = "manual",
) -> None:
    """Fire-and-forget wrapper for FastAPI BackgroundTasks."""
    try:
        run_catalog_scan(datasource, connection_id, trigger=trigger)
    except Exception as e:
        logger.error(
            "Background catalog scan failed for %s/%s: %s",
            datasource,
            connection_id,
            e,
            exc_info=True,
        )
        try:
            get_connections_store().update_catalog_metadata(
                datasource,
                connection_id,
                scan_status="failed",
            )
        except Exception:
            pass
