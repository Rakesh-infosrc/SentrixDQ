"""
Dashboard Lineage Service — FIXED VERSION

Scans all Databricks Lakeview dashboards across all active connections,
extracts table-level lineage from widget SQL, and caches the result in
Firestore collection `dashboard_lineage` as:

  **Canonical doc_id** = table FQN lowercased; only ``/`` is escaped as ``_SLASH_``
  (e.g. ``workspace.dqx.products``). All writes use this id.

  **Legacy doc_id** (read + auto-consolidate): some older data used ``.`` → ``_DOT_``.
  On read, legacy docs are merged into the canonical id and the legacy document is removed.

  data    = {
      table_fqn: str,
      dashboards: [ {id, title, url, connection_id, datasource, widgets_count, impact_score} ],
      updated_at: SERVER_TIMESTAMP
  }

The /business/impact endpoint reads exclusively from this cache.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.services.platform.store_factory import get_connections_store, get_dashboard_lineage_store, get_secret_store
from app.services.lineage_service import LineageService

logger = logging.getLogger(__name__)

_LINEAGE_COLLECTION = "dashboard_lineage"
_EXTRACTION_STATUS_DOC = "_extraction_status"  # singleton doc to track last run


class DashboardLineageService:
    """Extract dashboard → table lineage and persist to Firestore."""

    def __init__(self) -> None:
        self._fs = get_dashboard_lineage_store()
        self.db = self._fs.client
        self.col = self._fs.lineage_col

    def _col(self, connection_id: str | None = None):
        """Lineage collection; scoped to connection catalog on Databricks when connection_id is set."""
        if connection_id and hasattr(self._fs, "lineage_col_for"):
            return self._fs.lineage_col_for(connection_id)
        return self.col

    def _get_best_connection_id(self) -> str | None:
        """Find the first active Databricks connection ID."""
        try:
            conn_store = get_connections_store()
            conns = conn_store.list_connections("databricks")
            if conns:
                # Return the first one that has an ID
                return conns[0].get("connection_id") or conns[0].get("id")
        except Exception as e:
            logger.warning(f"[LineageSync] Failed to find best connection: {e}")
        return "default"  # Fallback to default if all else fails

    # ------------------------------------------------------------------
    # EXTRACTION (background task)
    # ------------------------------------------------------------------

    async def extract_all_lineage(self, org_id: str = "root") -> dict[str, Any]:
        """
        Scans every Databricks connection, fetches all Lakeview dashboards,
        parses widget SQL to find referenced tables, and stores a reverse
        index  (table_fqn → dashboards[]) in Firestore.
        """
        from app.core.config import get_settings
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        from app.services.dashboard.lineage_extraction_observability import log_extraction_perf
        from app.services.dashboard.lineage_extraction_orchestration import should_skip_global_lineage_extraction

        settings = get_settings()
        t0 = time.perf_counter()
        refresh_source = str(org_id)

        skip, overlap_reason = should_skip_global_lineage_extraction(
            self.col,
            overlap_skip_sec=settings.lineage_global_extraction_overlap_skip_sec,
            stale_lock_takeover_sec=settings.lineage_stale_lock_takeover_sec,
        )
        if skip:
            log_extraction_perf(
                logger,
                scope="global",
                outcome="skipped",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_source,
                reason=overlap_reason,
            )
            return {"connections_scanned": 0, "dashboards_scanned": 0, "tables_discovered": 0, "errors": 0, "skipped": 1}

        logger.info("[LineageSync] Starting global dashboard lineage extraction …")

        global_map: dict[str, dict[str, Any]] = {}
        stats: dict[str, Any] = {
            "connections_scanned": 0,
            "dashboards_scanned": 0,
            "tables_discovered": 0,
            "errors": 0,
            "batches_committed": 0,
            "widgets_processed": 0,
            "firestore_writes": 0,
        }
        extraction_marked_running = False
        extraction_failed = False
        global_err = ""

        try:
            # 1. Iterate every Databricks connection
            conn_store = get_connections_store()
            secret_store = get_secret_store()

            all_conns = conn_store.list_connections("databricks")
            if not all_conns:
                logger.warning("[LineageSync] No Databricks connections found — aborting.")
                return stats

            started_iso = datetime.now(timezone.utc).isoformat()
            self.col.document(_EXTRACTION_STATUS_DOC).set(
                {
                    "status": "running",
                    "started_at": self._fs.server_timestamp,
                    "started_at_client_iso": started_iso,
                    "triggered_by": org_id,
                    "refresh_source": refresh_source,
                }
            )
            extraction_marked_running = True

            for conn in all_conns:
                ds_type = conn.get("datasource", "databricks")
                conn_id = conn.get("connection_id") or conn.get("id")
                conn_name = conn.get("name") or conn_id
                
                # Fetch secret
                secret = secret_store.load_secret("databricks", conn_id)
                if not secret:
                    stats["errors"] += 1
                    continue

                stats["connections_scanned"] += 1
                connector = DatabricksLakeviewConnector(
                    host=secret.get("host", ""),
                    token=secret.get("token", ""),
                )

                # Get all dashboards in this connection
                dashboards = await connector.fetch_dashboards()
                host = _normalize_databricks_host(secret.get("host", ""))

                for dash in dashboards:
                    dash_id = dash["id"]
                    dash_title = dash.get("title") or "Untitled"
                    
                    try:
                        # Use extract_full_metadata to get widgets and SQL
                        metadata = await connector.extract_full_metadata(dash_id)
                        widgets = metadata.get("widgets", [])
                        widget_count = len(widgets)
                    except Exception as exc:
                        logger.warning("[LineageSync] Failed to fetch widgets for %s: %s", dash_title, exc)
                        stats["errors"] += 1
                        continue

                    stats["dashboards_scanned"] += 1
                    stats["widgets_processed"] = int(stats.get("widgets_processed", 0)) + len(widgets)
                    # Map tables to widgets in THIS dashboard
                    table_to_widgets: dict[str, list[dict]] = {}
                    for widget in widgets:
                        # Identify tables this widget depends on
                        dependent_tables = set()
                        
                        # 1. Use Databricks' own lineage metadata if available
                        for lineage_item in widget.get("lineage", []):
                            tname = lineage_item.get("table_name")
                            if tname:
                                dependent_tables.add(tname.lower().strip())
                                
                        # 2. Fallback/Supplement with our SQL extraction
                        for sql in widget.get("sql_queries", []):
                            extracted = _extract_tables_from_sql(sql)
                            dependent_tables.update(extracted)
                        
                        for t_fqn in dependent_tables:
                            if t_fqn not in table_to_widgets:
                                table_to_widgets[t_fqn] = []
                            
                            # Add widget metadata
                            if not any(w["id"] == widget.get("widget_id") for w in table_to_widgets[t_fqn]):
                                table_to_widgets[t_fqn].append(self._map_widget(widget))

                    # Distinct tables in this dashboard
                    tables_in_dash = set(table_to_widgets.keys())
                    impact_score = self._calc_impact_score(widget_count, len(tables_in_dash))

                    for table_fqn, dash_widgets in table_to_widgets.items():
                        if table_fqn not in global_map:
                            global_map[table_fqn] = {
                                "dashboards": [],
                                "pipeline": None,
                                "downstream": []
                            }
                        
                        if not any(d["id"] == dash_id for d in global_map[table_fqn]["dashboards"]):
                            global_map[table_fqn]["dashboards"].append({
                                "id": dash_id,
                                "title": dash_title,
                                "url": f"{host}/sql/dashboardsv3/{dash_id}",
                                "connection_id": conn_id,
                                "connection_name": conn_name,
                                "datasource": ds_type,
                                "widgets_count": len(dash_widgets),
                                "impact_score": impact_score,
                                "widgets": dash_widgets,
                            })

                            # [NEW] Also save the FULL dashboard definition (ALL widgets) to the 'dashboards' collection
                            try:
                                d_col = self._fs.dashboards_col()
                                # Map ALL widgets in this dashboard for the master collection
                                all_widgets_mapped = [self._map_widget(w) for w in widgets]
                                
                                d_col.document(dash_id).set({
                                    "id": dash_id,
                                    "name": dash_title,
                                    "url": f"{host}/sql/dashboardsv3/{dash_id}",
                                    "connection_id": conn_id,
                                    "connection_name": conn_name,
                                    "datasource": ds_type,
                                    "widgets": all_widgets_mapped,
                                    "widgets_count": len(all_widgets_mapped),
                                    "updated_at": self._fs.server_timestamp
                                }, merge=True)
                                stats["firestore_writes"] = int(stats.get("firestore_writes", 0)) + 1
                            except Exception as d_err:
                                logger.warning(f"[LineageSync] Failed to save dashboard {dash_id} to master collection: {d_err}")

            stats["tables_discovered"] = len(global_map)
            
            # 2. Enrich and Persist
            from app.services.lineage_service import LineageService
            best_conn_id = self._get_best_connection_id()
            lineage_svc = LineageService("databricks", best_conn_id or "default")
            
            items = list(global_map.items())
            BATCH_SIZE = 50
            for i in range(0, len(items), BATCH_SIZE):
                batch = self.db.batch()
                for tname, data in items[i:i + BATCH_SIZE]:
                    try:
                        from app.services.lineage.request_lineage_cache import request_lineage_cache_scope

                        with request_lineage_cache_scope():
                            data["pipeline"] = lineage_svc.get_upstream_pipeline(tname)
                            data["downstream_pipelines"] = lineage_svc.get_downstream_pipelines(tname)
                            data["downstream"] = lineage_svc.get_downstream_table_ids(None, tname)[:20]
                            data["lineage_dag"] = lineage_svc.build_lineage_graph(
                                tname, max_depth=2, enrich_dq_stats=False
                            )
                            lineage_svc.snapshot_cached_table_lineage(
                                tname,
                                lineage_dag=data.get("lineage_dag") if isinstance(data.get("lineage_dag"), dict) else None,
                                pipeline=data.get("pipeline") if isinstance(data.get("pipeline"), dict) else None,
                                reason="global_lineage_sync",
                            )
                        
                        doc_id = _table_to_doc_id(tname)
                        batch.set(self.col.document(doc_id), {
                            "table_fqn": tname,
                            "dashboards": data["dashboards"],
                            "pipeline": data["pipeline"],
                            "downstream": data["downstream"],
                            "downstream_pipelines": data.get("downstream_pipelines", []),
                            "lineage_dag": data.get("lineage_dag", {}),
                            "updated_at": self._fs.server_timestamp,
                            # Clear stale per-table "running" left by refresh_single_table; merge=True
                            # otherwise preserves old extraction_status while global _extraction_status is completed.
                            "extraction_status": "completed",
                            "lineage_cached": True,
                            "progress": self._fs.delete_field,
                        }, merge=True)
                    except Exception as e:
                        logger.warning("[LineageSync] Failed to enrich %s: %s", tname, e)
                batch.commit()
                stats["batches_committed"] = int(stats.get("batches_committed", 0)) + 1
                stats["firestore_writes"] = int(stats.get("firestore_writes", 0)) + len(
                    items[i : i + BATCH_SIZE]
                )

        except Exception as e:
            logger.error("[LineageSync] Global extraction failed: %s", e)
            stats["errors"] += 1
            extraction_failed = True
            global_err = str(e)
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if extraction_marked_running:
                if extraction_failed:
                    self._mark_extraction_failed(global_err or "unknown", stats, refresh_source)
                else:
                    self._mark_done(stats, duration_ms=elapsed_ms, refresh_source=refresh_source)
            if extraction_failed:
                outcome = "failed"
            elif not extraction_marked_running:
                outcome = "aborted_no_connections"
            else:
                outcome = "completed"
            log_extraction_perf(
                logger,
                scope="global",
                outcome=outcome,
                duration_ms=elapsed_ms,
                refresh_source=refresh_source,
                dashboards_scanned=int(stats.get("dashboards_scanned", 0)),
                tables_touched=int(stats.get("tables_discovered", 0)),
                connections_scanned=int(stats.get("connections_scanned", 0)),
                errors=int(stats.get("errors", 0)),
                batches_committed=int(stats.get("batches_committed", 0)),
                widgets_processed=int(stats.get("widgets_processed", 0)),
                firestore_writes=int(stats.get("firestore_writes", 0)),
            )
            return stats

    async def refresh_single_table(self, datasource: str, table_name: str, connection_id: str | None = None) -> dict[str, Any]:
        """
        Triggers a focused, high-speed refresh for ONE table.
        Scans dashboards specifically for this asset across the environment.
        """
        from app.core.config import get_settings
        from app.services.dashboard.lineage_extraction_observability import log_extraction_perf
        from app.services.dashboard.lineage_extraction_orchestration import should_skip_table_lineage_refresh

        settings = get_settings()
        t0 = time.perf_counter()
        refresh_src = f"table:{connection_id or 'ALL'}"

        logger.info(f" [LineageRefresh] Starting single-table sync for {table_name} (Conn: {connection_id or 'ALL'})")

        doc_id = _table_to_doc_id(table_name)
        lineage_col = self._col(connection_id)
        prev_snap = lineage_col.document(doc_id).get()
        prev_data = prev_snap.to_dict() if prev_snap.exists else None
        skip_tbl, tbl_reason = should_skip_table_lineage_refresh(
            prev_data,
            cooldown_sec=settings.lineage_table_refresh_cooldown_sec,
        )
        if skip_tbl:
            log_extraction_perf(
                logger,
                scope="table",
                outcome="skipped",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                reason=tbl_reason,
            )
            return {"status": "skipped", "reason": tbl_reason}

        # [CRITICAL] Update status to 'running' IMMEDIATELY and CLEAR OLD DATA
        try:
            started_iso = datetime.now(timezone.utc).isoformat()
            lineage_col.document(doc_id).set(
                {
                    "table_name": table_name,
                    "extraction_status": "running",
                    "last_run": self._fs.server_timestamp,
                    "single_refresh_started_iso": started_iso,
                    "lineage_cached": False,
                    "dashboards": [],
                    "dashboard_count": 0,
                    "widget_count": 0,
                },
                merge=True,
            )
        except Exception as st_err:
            logger.warning(f"Failed to set running status: {st_err}")

        ds_norm = (datasource or "").strip().lower()
        if ds_norm in ("bigquery", "bq"):
            return await self._refresh_bigquery_table_business_impact(
                table_name=table_name,
                connection_id=connection_id,
                doc_id=doc_id,
                refresh_src=refresh_src,
                t0=t0,
            )

        try:
            from app.services.platform.store_factory import get_connections_store
            conns = get_connections_store().list_connections(datasource)
            
            # [NEW] Filter by connection_id if provided
            if connection_id:
                conns = [c for c in conns if (c.get("connection_id") or c.get("id")) == connection_id]
                if not conns:
                    logger.warning(f" [LineageRefresh] Requested connection {connection_id} not found for {datasource}")
                    return {"status": "failed", "reason": "connection_not_found"}

            pipeline = None
            downstream = []
            dag = {}
            downstream_pipes = []
            dashboards_using_table = []
            
            for conn in conns:
                cid = conn.get("connection_id") or conn.get("id")
                from app.services.lineage_service import LineageService
                from app.services.lineage.request_lineage_cache import request_lineage_cache_scope

                with request_lineage_cache_scope():
                    svc = LineageService(datasource, cid)

                    # Check Technical Lineage in this connection (cached per table within scope)
                    try:
                        p = svc.get_upstream_pipeline(table_name)
                        if p:
                            pipeline = p

                        d = svc.get_downstream_table_ids(None, table_name)[:20]
                        if d:
                            downstream.extend(d)

                        g = svc.build_lineage_graph(table_name, max_depth=3, enrich_dq_stats=False)
                        if g and g.get("nodes"):
                            dag = g

                        dp = svc.get_downstream_pipelines(table_name)
                        if dp:
                            downstream_pipes.extend(dp)

                        svc.snapshot_cached_table_lineage(
                            table_name,
                            lineage_dag=dag if isinstance(dag, dict) else None,
                            pipeline=pipeline if isinstance(pipeline, dict) else None,
                            reason="refresh_single_table",
                        )
                    except Exception as e:
                        logger.warning(f"[LineageSync] Technical lineage failed in {cid} for {table_name}: {e}")

                # Check Dashboards in this connection
                secret = get_secret_store().load_secret("databricks", cid)
                if not secret: continue
                
                from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
                connector = DatabricksLakeviewConnector(secret.get("host", ""), secret.get("token", ""))
                dashes = await connector.fetch_dashboards()
                

                async def scan_dashboard(d_meta):
                    did = d_meta["id"]
                    # Start with basic info so we never lose the record
                    base_result = {
                        "id": did,
                        "title": d_meta.get("title") or "Untitled Dashboard",
                        "url": f"{_normalize_databricks_host(secret.get('host', ''))}/sql/dashboardsv3/{did}",
                        "connection_id": cid,
                        "connection_name": conn.get("name", cid),
                        "widgets_count": 0,
                        "is_impacted": False,
                        "widgets": [],
                        "full_widgets": []
                    }
                    
                    try:
                        metadata = await connector.extract_full_metadata(did)
                        raw_widgets = metadata.get("widgets", [])
                        
                        # Map ALL widgets for the master library
                        mapped_widgets = [self._map_widget(w) for w in raw_widgets]
                        
                        # Filter impacted ones - Use robust extraction with fuzzy matching for FQN variants
                        target_fqn = table_name.lower().strip()
                        target_variants = _name_variants(target_fqn)
                        
                        impacted = []
                        for w in mapped_widgets:
                            # 1. Fast text-based check for the base table name
                            if target_variants[-1] in w["sql"].lower():
                                # 2. Robust verification using SQL extraction
                                extracted = _extract_tables_from_sql(w["sql"])
                                if not extracted:
                                    # Fallback: If extractor failed but base name is present, assume impact
                                    impacted.append(w)
                                else:
                                    # Match against any of our target variants (catalog.schema.table, schema.table, table)
                                    if any(t.lower() in target_variants for t in extracted) or \
                                       any(any(v == t.lower() for v in target_variants) for t in extracted):
                                        impacted.append(w)
                        
                        base_result.update({
                            "title": d_meta.get("title") or metadata.get("title") or base_result["title"],
                            "widgets_count": len(mapped_widgets),
                            "impacted_widgets_count": len(impacted),
                            "widgets": impacted,
                            "full_widgets": mapped_widgets,
                            "is_impacted": len(impacted) > 0,
                            "impact_score": self._calc_impact_score(len(mapped_widgets), 1) if len(impacted) > 0 else 0
                        })
                    except Exception as dash_err:
                        logger.warning(f"[LineageSync] Partial metadata for {did}: {dash_err}")
                    
                    return base_result

                # Run scans in parallel chunks
                import asyncio
                CHUNK_SIZE = 10
                processed_count = 0
                for i in range(0, len(dashes), CHUNK_SIZE):
                    chunk = dashes[i:i+CHUNK_SIZE]
                    results = await asyncio.gather(*(scan_dashboard(d) for d in chunk))
                    
                    processed_count += len(chunk)
                    # [NEW] Update progress in Firestore for real-time UI feedback
                    try:
                        doc_id = _table_to_doc_id(table_name)
                        lineage_col.document(doc_id).set({
                            "progress": {
                                "current": processed_count,
                                "total": len(dashes),
                                "percent": round((processed_count / len(dashes)) * 100) if len(dashes) > 0 else 0
                            }
                        }, merge=True)
                    except: pass
                    
                    # 1. [ROBUST] Save EVERY dashboard to the master library IMMEDIATELY
                    d_col = (
                        self._fs.dashboards_col_for(cid)
                        if hasattr(self._fs, "dashboards_col_for")
                        else self._fs.dashboards_col()
                    )
                    for r in results:
                        if not r: continue
                        try:
                            # Use a clean dict to avoid any Firestore serialization issues
                            doc_id = r["id"]
                            d_col.document(doc_id).set({
                                "id": doc_id,
                                "name": r["title"],
                                "url": r["url"],
                                "widgets": r["full_widgets"],
                                "widgets_count": r["widgets_count"],
                                "updated_at": self._fs.server_timestamp,
                                "connection_id": cid,
                                "connection_name": conn.get("name", cid)
                            }, merge=True)
                            logger.info(f" [LineageSync] Successfully saved dashboard to master library: {doc_id} ({r['title']})")
                        except Exception as save_err:
                            logger.error(f" [LineageSync] FAILED to save dashboard {r.get('id')}: {save_err}")
                    
                    impacted_chunk = [r for r in results if r.get("is_impacted")]
                    # 2. Update the lineage document incrementally
                    if impacted_chunk:
                        try:
                            doc_id = _table_to_doc_id(table_name)
                            lineage_col.document(doc_id).update(
                                {
                                    "dashboards": self._fs.array_union(impacted_chunk),
                                    "dashboard_count": self._fs.increment(len(impacted_chunk)),
                                    "widget_count": self._fs.increment(
                                        sum(d.get("impacted_widgets_count", 0) for d in impacted_chunk)
                                    ),
                                }
                            )
                        except Exception as up_err:
                            logger.warning(f"Failed incremental lineage update: {up_err}")

                    dashboards_using_table.extend(impacted_chunk)

            # 3. Update Firestore
            doc_id = _table_to_doc_id(table_name)
            
            # Final sanity check on dashboards
            for dash in dashboards_using_table:
                logger.info(f"  - Ready to save dash {dash['title']} with {len(dash.get('widgets', []))} widgets")
            
            update_data = {
                "table_fqn": table_name,
                "pipeline": pipeline,
                "downstream": downstream,
                "downstream_pipelines": downstream_pipes,
                "lineage_dag": dag,
                "dashboards": dashboards_using_table,
                "extraction_status": "completed",
                "lineage_cached": True,
                "updated_at": self._fs.server_timestamp,
            }
            lineage_col.document(doc_id).set(update_data, merge=True)
            logger.info(f"[LineageSync] Targeted refresh DONE for {table_name}. Found {len(dashboards_using_table)} dashboards.")
            widget_total = sum(len(d.get("widgets", []) or []) for d in dashboards_using_table)
            log_extraction_perf(
                logger,
                scope="table",
                outcome="completed",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                dashboards_scanned=len(dashboards_using_table),
                widgets_processed=widget_total,
            )
            return update_data
        except Exception as e:
            logger.error(f"[LineageSync] Targeted refresh FAILED for {table_name}: {e}")
            log_extraction_perf(
                logger,
                scope="table",
                outcome="failed",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                errors=1,
                error=str(e)[:500],
            )
            return {}

    async def _refresh_bigquery_table_business_impact(
        self,
        *,
        table_name: str,
        connection_id: str | None,
        doc_id: str,
        refresh_src: str,
        t0: float,
    ) -> dict[str, Any]:
        """
        BigQuery business-impact refresh: SQL catalog scan + snapshot downstream (no Lakeview/UC).
        """
        from app.services.dashboard.lineage_extraction_observability import log_extraction_perf
        from app.services.lineage.extractors.bigquery_business_impact import (
            read_downstream_tables_from_lineage_snapshot,
            scan_dashboard_catalog_for_table,
        )

        if not connection_id:
            log_extraction_perf(
                logger,
                scope="table",
                outcome="failed",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                errors=1,
                error="connection_id_required",
            )
            return {"status": "failed", "reason": "connection_id_required"}

        try:
            dashboards = scan_dashboard_catalog_for_table(
                table_name,
                connection_id=connection_id,
                datasource="bigquery",
            )
            downstream = read_downstream_tables_from_lineage_snapshot(
                datasource="bigquery",
                connection_id=connection_id,
                table_name=table_name,
            )
            widget_total = sum(len(d.get("widgets") or []) for d in dashboards)
            update_data = {
                "table_fqn": table_name,
                "dashboards": dashboards,
                "downstream": downstream,
                "extraction_status": "completed",
                "lineage_cached": True,
                "dashboard_count": len(dashboards),
                "widget_count": widget_total,
                "updated_at": self._fs.server_timestamp,
                "datasource": "bigquery",
            }
            lineage_col.document(doc_id).set(update_data, merge=True)
            logger.info(
                "[LineageSync] BQ business impact refresh DONE for %s: %s dashboards, %s downstream",
                table_name,
                len(dashboards),
                len(downstream),
            )
            log_extraction_perf(
                logger,
                scope="table",
                outcome="completed",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                dashboards_scanned=len(dashboards),
                widgets_processed=widget_total,
            )
            return update_data
        except Exception as e:
            logger.error("[LineageSync] BQ business impact refresh FAILED for %s: %s", table_name, e)
            log_extraction_perf(
                logger,
                scope="table",
                outcome="failed",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                refresh_source=refresh_src,
                table_name=table_name,
                errors=1,
                error=str(e)[:500],
            )
            return {"status": "failed", "error": str(e)}

    def save_technical_lineage(self, table_name: str, data: dict[str, Any]) -> None:
        """Manually updates the technical lineage parts of a table's cache doc."""
        doc_id = _table_to_doc_id(table_name)
        try:
            update_data = {
                "table_fqn": table_name,
                "updated_at": self._fs.server_timestamp,
            }
            # Only update what's provided
            if "upstream" in data: update_data["upstream"] = data["upstream"]
            if "downstream" in data: update_data["downstream"] = data["downstream"]
            if "pipeline" in data: update_data["pipeline"] = data["pipeline"]
            if "lineage_dag" in data: update_data["lineage_dag"] = data["lineage_dag"]
            
            lineage_col.document(doc_id).set(update_data, merge=True)
            logger.info(f"[LineageSync] Manually updated technical lineage for {table_name}")
        except Exception as e:
            logger.error(f"[LineageSync] Failed to save manual tech lineage for {table_name}: {e}")

    def get_lineage_for_table(self, table_name: str, connection_id: str | None = None) -> dict[str, Any]:
        """Reads consolidated lineage from Firestore/Delta; consolidates legacy ``_DOT_`` doc ids into canonical."""
        table_name = table_name.lower().strip()
        canonical_id = _table_to_doc_id(table_name)
        legacy_id = _legacy_table_to_doc_id(table_name)
        if legacy_id == canonical_id:
            legacy_id = None

        lineage_col = self._col(connection_id)

        logger.info(
            "[LineageSync] Fetching lineage for %s (canonical_id=%s, connection_id=%s)",
            table_name,
            canonical_id,
            connection_id,
        )

        try:
            can_ref = lineage_col.document(canonical_id)
            can_snap = can_ref.get()
            can_data = can_snap.to_dict() if can_snap.exists else None

            leg_data: dict[str, Any] | None = None
            leg_ref = None
            if legacy_id:
                leg_ref = lineage_col.document(legacy_id)
                leg_snap = leg_ref.get()
                leg_data = leg_snap.to_dict() if leg_snap.exists else None

            if legacy_id and leg_data:
                if can_data:
                    merged = _merge_table_lineage_docs(can_data, leg_data)
                    can_ref.set(merged, merge=True)
                    leg_ref.delete()
                    logger.info(
                        "[LineageSync] Consolidated legacy id %r into canonical %r",
                        legacy_id,
                        canonical_id,
                    )
                    return merged
                can_ref.set(leg_data, merge=True)
                leg_ref.delete()
                logger.info(
                    "[LineageSync] Migrated legacy id %r -> canonical %r",
                    legacy_id,
                    canonical_id,
                )
                return leg_data

            if can_data:
                logger.info(
                    "  - Found exact match. Dashboards: %s",
                    len(can_data.get("dashboards", []) or []),
                )
                return can_data

            logger.info("  - No exact match for %s. Trying fuzzy lookup...", canonical_id)
            short_name = table_name.split(".")[-1]
            results = lineage_col.where("table_fqn", ">=", short_name).limit(10).get()
            for r in results:
                data = r.to_dict() or {}
                fqn = (data.get("table_fqn") or "").lower()
                if fqn == table_name or fqn.endswith(f".{table_name}") or table_name.endswith(f".{fqn}"):
                    logger.info("  - Found fuzzy match: %s doc_id=%s", fqn, r.id)
                    if legacy_id and r.id == legacy_id and r.id != canonical_id:
                        if can_snap.exists:
                            merged = _merge_table_lineage_docs(can_snap.to_dict() or {}, data)
                        else:
                            merged = data
                        can_ref.set(merged, merge=True)
                        r.reference.delete()
                        logger.info(
                            "[LineageSync] Fuzzy hit was legacy id %r; consolidated to %r",
                            r.id,
                            canonical_id,
                        )
                        return merged
                    return data
        except Exception as e:
            logger.error("[LineageSync] Error fetching lineage for %s: %s", table_name, e)

        return {}

    def get_extraction_status(self) -> dict[str, Any]:
        """Returns the last extraction run status from Firestore."""
        try:
            doc = self.col.document(_EXTRACTION_STATUS_DOC).get()
            return doc.to_dict() if doc.exists else {"status": "never_run"}
        except Exception:
            return {"status": "unknown"}

    def get_dashboards_for_table(
        self,
        table_name: str,
        connection_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Returns cached dashboard links for a table (reads dashboard_lineage store)."""
        data = self.get_lineage_for_table(table_name, connection_id=connection_id)
        return list(data.get("dashboards", []) or [])

    def get_all_table_lineage(self) -> list[dict[str, Any]]:
        """Returns all table → dashboard mappings from Firestore (for debug/admin)."""
        try:
            docs = self.col.stream()
            return [
                d.to_dict() for d in docs
                if d.id != _EXTRACTION_STATUS_DOC
            ]
        except Exception as exc:
            logger.error("[LineageSync] Failed to stream lineage collection: %s", exc)
            return []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _mark_done(self, stats: dict[str, Any], *, duration_ms: float | None = None, refresh_source: str = "") -> None:
        try:
            payload: dict[str, Any] = {
                "status": "completed",
                "completed_at": self._fs.server_timestamp,
                "stats": stats,
            }
            if duration_ms is not None:
                payload["last_duration_ms"] = round(float(duration_ms), 1)
            if refresh_source:
                payload["last_refresh_source"] = refresh_source
            self.col.document(_EXTRACTION_STATUS_DOC).set(payload)
        except Exception as exc:
            logger.error("[LineageSync] Failed to mark extraction done: %s", exc)

    def _mark_extraction_failed(self, message: str, stats: dict[str, Any], refresh_source: str) -> None:
        try:
            self.col.document(_EXTRACTION_STATUS_DOC).set(
                {
                    "status": "failed",
                    "completed_at": self._fs.server_timestamp,
                    "last_error": (message or "")[:4000],
                    "stats": stats,
                    "last_refresh_source": refresh_source,
                }
            )
        except Exception as exc:
            logger.error("[LineageSync] Failed to mark extraction failed: %s", exc)

    def _map_widget(self, w):
        """Helper to unify widget structure for Firestore/UI"""
        w_sql_list = w.get("sql_queries", [])
        w_sql = "\n".join(w_sql_list) if w_sql_list else w.get("sql", "")
        return {
            "id": w.get("widget_id") or w.get("id") or "unknown",
            "title": w.get("title") or "Untitled Widget",
            "type": w.get("type", "unknown"),
            "sql": w_sql
        }

    def _calc_impact_score(self, widget_count: int, table_count: int) -> int:
        """Simple impact score: more widgets = higher impact."""
        return min(5, max(1, widget_count // 2 + (1 if table_count > 3 else 0)))


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _normalize_databricks_host(host: str) -> str:
    h = (host or "").strip().rstrip("/")
    if h.startswith("https://"):
        return h
    if h.startswith("http://"):
        return f"https://{h[len('http://'):]}"
    return f"https://{h}"


def _table_to_doc_id(table_fqn: str) -> str:
    """Canonical Firestore document id for a table FQN (slashes only escaped)."""
    return table_fqn.lower().strip().replace("/", "_SLASH_")


def _legacy_table_to_doc_id(table_fqn: str) -> str:
    """
    Legacy ids replaced ``.`` with ``_DOT_`` (and ``/`` with ``_SLASH_``).
    Reads merge into :func:`_table_to_doc_id`; all new writes use canonical only.
    """
    return table_fqn.lower().strip().replace(".", "_DOT_").replace("/", "_SLASH_")


def _merge_table_lineage_docs(canonical: dict[str, Any], legacy: dict[str, Any]) -> dict[str, Any]:
    """Merge two lineage payloads; canonical scalar keys win; dashboards union by dashboard id."""
    out = {**legacy, **canonical}
    dmap: dict[Any, dict[str, Any]] = {}
    for d in legacy.get("dashboards") or []:
        if isinstance(d, dict) and d.get("id") is not None:
            dmap[d["id"]] = dict(d)
    for d in canonical.get("dashboards") or []:
        if isinstance(d, dict) and d.get("id") is not None:
            dmap[d["id"]] = dict(d)
    if dmap:
        out["dashboards"] = list(dmap.values())
    return out


def _name_variants(table_fqn: str) -> list[str]:
    """Return look-up candidates: fqn, schema.table, table."""
    parts = table_fqn.lower().strip().split(".")
    variants = [table_fqn.lower().strip()]
    if len(parts) >= 2:
        variants.append(".".join(parts[-2:]))
    if len(parts) >= 1:
        variants.append(parts[-1])
    return list(dict.fromkeys(variants))  # deduplicate, preserve order


def _extract_tables_from_sql(sql: str) -> set[str]:
    """
    Improved SQL table extractor — catches FROM/JOIN clauses with backticks,
    multiline support, and catalog.schema.table formats.
    """
    import re
    tables: set[str] = set()
    # Handle multiline and extra spaces
    sql_clean = re.sub(r'\s+', ' ', sql)
    
    # Match:  FROM `catalog`.`schema`.`table` or FROM schema.table etc.
    # Pattern looks for FROM/JOIN followed by a sequence of [ident](.[ident])*
    pattern = re.compile(
        r"(?:FROM|JOIN)\s+((?:`?[a-zA-Z0-9_-]+`?\.?)+)",
        re.IGNORECASE,
    )
    for m in pattern.finditer(sql_clean):
        raw_table = m.group(1).strip().strip('.')
        # Clean backticks
        clean_table = raw_table.replace('`', '').lower()
        if clean_table:
            tables.add(clean_table)
    return tables


# Singleton — imported by routes_business and routes_lineage
lineage_sync_service = DashboardLineageService()
