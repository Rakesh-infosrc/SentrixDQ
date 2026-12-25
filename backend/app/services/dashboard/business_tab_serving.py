"""Build + cache Business Impact and Pipeline payloads (Firestore read-model + optional Redis)."""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.cache.business_tab_redis_cache import (
    redis_delete_business_impact,
    redis_get_business_impact,
    redis_get_pipeline,
    redis_set_business_impact,
    redis_set_pipeline,
)
from app.core.config import get_settings
from app.services.dashboard_lineage_service import (
    _extract_tables_from_sql,
    _name_variants,
    lineage_sync_service,
)

logger = logging.getLogger(__name__)
_CONN_CACHE: dict[str, str] = {}


def _datasource_supports_uc_pipeline(datasource: str) -> bool:
    """Unity Catalog live fallback for pipeline metadata (Databricks only)."""
    return (datasource or "").strip().lower() in ("databricks",)


def _is_bigquery_datasource(datasource: str) -> bool:
    return (datasource or "").strip().lower() in ("bigquery", "bq")


def _read_pipeline_from_lineage_snapshot(
    *,
    datasource: str,
    connection_id: str | None,
    table_name: str,
) -> dict[str, Any] | None:
    """Read ``pipeline`` from lineage snapshot Redis / Firestore (BQ refresh path)."""
    if not connection_id:
        return None
    try:
        from app.core.config import get_settings
        from app.cache.lineage_redis_cache import redis_get_lineage_snapshot
        from app.core.container import get_snapshot_repository

        settings = get_settings()
        snapshots = get_snapshot_repository()
        env = settings.environment.value
        conn_key = connection_id.strip()
        table = table_name.lower().strip()

        rpayload = redis_get_lineage_snapshot(env, datasource, conn_key, table)
        if isinstance(rpayload, dict):
            pipe = rpayload.get("pipeline")
            if isinstance(pipe, dict) and pipe:
                return pipe

        snap = snapshots.read_lineage_snapshot(datasource, conn_key, table)
        if snap:
            payload = dict(snap.get("payload") or {})
            pipe = payload.get("pipeline")
            if isinstance(pipe, dict) and pipe:
                return pipe
    except Exception as e:
        logger.debug("[pipeline] snapshot read failed table=%s: %s", table_name, e)
    return None


def _widget_sql_mentions_table(widget: dict[str, Any], variants: list[str]) -> bool:
    sql = str(widget.get("sql") or "").lower()
    if not sql:
        return False
    if any(v in sql for v in variants if v):
        return True
    extracted = _extract_tables_from_sql(sql)
    if not extracted:
        return False
    variant_set = set(variants)
    return any(t in variant_set for t in extracted) or any(
        any(v == t for v in variant_set) for t in extracted
    )


def _dashboards_from_master_catalog(
    table_name: str,
    connection_id: Optional[str] = None,
    *,
    datasource: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """
    Fallback when lineage snapshot has no dashboards.
    Databricks-only deployment uses snapshot/lineage stores — no Firestore master catalog.
    """
    return []


def _firestore_value_to_iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        try:
            return val.isoformat()
        except Exception:
            return str(val)
    return str(val)


def _impact_freshness_score(payload: dict[str, Any]) -> tuple[int, int, int]:
    """Richness tuple for cache vs Firestore comparison (higher wins)."""
    dashboards = [d for d in (payload.get("dashboards") or []) if isinstance(d, dict)]
    dash_n = int(payload.get("dashboard_count") or len(dashboards))
    widget_n = int(payload.get("widget_count") or 0)
    inline_n = 0
    for d in dashboards:
        widgets = [w for w in (d.get("widgets") or []) if isinstance(w, dict)]
        inline_n += len(widgets)
    widget_n = max(widget_n, inline_n)
    return (dash_n, widget_n, inline_n)


def build_business_impact_payload(
    *,
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
) -> dict[str, Any]:
    table_name = (table_name or "").lower().strip()
    is_bq = _is_bigquery_datasource(datasource)

    lineage_cache = lineage_sync_service.get_lineage_for_table(
        table_name,
        connection_id=connection_id,
    )
    cached_dashboards = list(lineage_cache.get("dashboards", []) or [])

    if connection_id and connection_id != "default":
        filtered = [
            d
            for d in cached_dashboards
            if d.get("connection_id") == connection_id or d.get("connection_name") == connection_id
        ]
        # Keep unfiltered list if connection metadata on dashboards does not match the asset scope.
        if filtered:
            cached_dashboards = filtered

    if not cached_dashboards:
        if is_bq:
            from app.services.lineage.extractors.bigquery_business_impact import (
                scan_dashboard_catalog_for_table,
            )

            cached_dashboards = scan_dashboard_catalog_for_table(
                table_name,
                connection_id=connection_id,
                datasource=datasource,
            )
        elif connection_id and connection_id != "default":
            try:
                from app.services.dashboard.dashboard_catalog_service import read_widgets_for_table

                catalog_hit = read_widgets_for_table(
                    connection_id,
                    table_name,
                    datasource=datasource,
                )
                cached_dashboards = list(catalog_hit.get("dashboards") or [])
            except Exception as exc:
                logger.debug("[business-impact] dashboard catalog read failed: %s", exc)
            if not cached_dashboards:
                cached_dashboards = _dashboards_from_master_catalog(table_name, connection_id)
        else:
            cached_dashboards = _dashboards_from_master_catalog(table_name, connection_id)

    if is_bq and connection_id:
        from app.services.lineage.extractors.bigquery_business_impact import (
            read_downstream_tables_from_lineage_snapshot,
        )

        snapshot_down = read_downstream_tables_from_lineage_snapshot(
            datasource=datasource,
            connection_id=connection_id,
            table_name=table_name,
        )
        downstream_tables = snapshot_down or list(lineage_cache.get("downstream", []) or [])
    else:
        downstream_tables = list(lineage_cache.get("downstream", []) or [])

    if is_bq:
        impact_extraction_status = str(lineage_cache.get("extraction_status") or "idle")
        impact_progress = lineage_cache.get("progress")
        global_extraction_meta: dict[str, Any] = {}
        last_status = impact_extraction_status
    else:
        global_extraction_meta = lineage_sync_service.get_extraction_status()
        last_status = global_extraction_meta.get("status", "never_run")
        impact_extraction_status = last_status
        impact_progress = global_extraction_meta.get("progress")

    impacted_dashboards = []
    total_widgets = 0
    total_impact = 0

    for d in cached_dashboards:
        widgets = list(d.get("widgets") or d.get("full_widgets") or [])
        wcount = int(d.get("widgets_count") or d.get("impacted_widgets_count") or len(widgets) or 0)
        iscore = d.get("impact_score", 1)
        total_widgets += wcount
        total_impact += iscore
        level = "HIGH" if iscore >= 4 else "MEDIUM" if iscore >= 2 else "LOW"
        title = d.get("title") or d.get("name") or "Untitled Dashboard"
        url = str(d.get("url") or "").replace("https://https://", "https://")
        impacted_dashboards.append(
            {
                "id": d.get("id", ""),
                "name": title,
                "title": title,
                "url": url,
                "connection_name": d.get("connection_name", ""),
                "widgets_count": wcount,
                "impact_level": level,
                "widgets": widgets,
            }
        )

    avg_widgets = total_widgets // max(len(impacted_dashboards), 1)
    impact_score = (len(impacted_dashboards) * 10) + (avg_widgets * 2) + (len(downstream_tables) * 5)
    critical_impact = impact_score > 25 or any(d["impact_level"] == "HIGH" for d in impacted_dashboards)

    if not impacted_dashboards and not downstream_tables:
        if is_bq:
            summary = (
                f"No registered dashboards reference '{table_name}' in stored widget SQL. "
                "Downstream table lineage appears after a table lineage refresh. "
                "Looker / Looker Studio dashboard impact is planned for a future release."
            )
        elif last_status == "never_run":
            summary = (
                "Dashboard lineage has never been extracted. "
                "Go to the Governance Hub and click 'Refresh Dashboard Mapping' to scan all dashboards."
            )
        elif last_status == "running":
            summary = "Dashboard lineage extraction is currently running. Check back in a few minutes."
        else:
            summary = (
                f"No dashboards found for '{table_name}'. "
                "This table may not be referenced by any saved Lakeview dashboard, "
                "or extraction may need to run again."
            )
    else:
        parts = []
        if impacted_dashboards:
            parts.append(f"{len(impacted_dashboards)} dashboard(s) directly depend on this table.")
        if downstream_tables:
            parts.append(f"{len(downstream_tables)} downstream table(s) are at risk.")
        if critical_impact:
            parts.append("Critical business exposure detected.")
        summary = " ".join(parts)

    out = {
        "datasource": datasource,
        "table_name": table_name,
        "dashboard_count": len(impacted_dashboards),
        "widget_count": total_widgets,
        "impact_score": impact_score,
        "critical_impact": critical_impact,
        "dashboards": impacted_dashboards,
        "downstream_tables": downstream_tables,
        "summary": summary,
        "lineage_cached": bool(lineage_cache),
        "extraction_status": impact_extraction_status,
        "progress": impact_progress,
        "kpis": [],
        "widgets": [],
        "_meta": {
            "read_mode": "bq_snapshot_sql_scan" if is_bq else "firestore",
            "impact_mode": "bigquery_sql_catalog" if is_bq else "lakeview_dashboard_lineage",
            "looker_integration": "planned" if is_bq else None,
            "table_lineage_updated_at_iso": _firestore_value_to_iso(lineage_cache.get("updated_at")),
            "table_refresh_started_iso": lineage_cache.get("single_refresh_started_iso"),
            "table_doc_extraction_status": lineage_cache.get("extraction_status"),
            "table_doc_progress": lineage_cache.get("progress"),
            "global_extraction": {
                "status": global_extraction_meta.get("status"),
                "last_refresh_source": global_extraction_meta.get("last_refresh_source"),
                "last_duration_ms": global_extraction_meta.get("last_duration_ms"),
                "started_at_client_iso": global_extraction_meta.get("started_at_client_iso"),
                "last_error": global_extraction_meta.get("last_error"),
            },
        },
    }
    return out


def build_pipeline_payload(
    *,
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
) -> dict[str, Any]:
    settings = get_settings()
    conn_id = connection_id

    if not conn_id:
        if table_name in _CONN_CACHE:
            conn_id = _CONN_CACHE[table_name]
        else:
            try:
                from app.services.platform.store_factory import get_summary_store

                assets = get_summary_store().list_summaries(settings.environment.value, datasource)
                for a in assets:
                    if a.get("table_name") == table_name:
                        conn_id = a.get("connection_id")
                        if conn_id:
                            _CONN_CACHE[table_name] = conn_id
                        break
            except Exception:
                pass

    table_name_norm = (table_name or "").lower().strip()
    lineage_cache = lineage_sync_service.get_lineage_for_table(
        table_name_norm,
        connection_id=conn_id,
    )
    pipeline = lineage_cache.get("pipeline")

    if not pipeline and _is_bigquery_datasource(datasource) and conn_id:
        pipeline = _read_pipeline_from_lineage_snapshot(
            datasource=datasource,
            connection_id=conn_id,
            table_name=table_name_norm,
        )
        if not pipeline:
            try:
                from app.services.lineage.extractors.bigquery_pipeline import (
                    discover_upstream_bigquery_pipeline,
                )

                pipeline = discover_upstream_bigquery_pipeline(
                    connection_id=conn_id,
                    table_name=table_name_norm,
                )
                if pipeline:
                    lineage_sync_service.save_technical_lineage(table_name_norm, {"pipeline": pipeline})
            except Exception as e:
                logger.warning("[pipeline] BQ live discovery failed for %s: %s", table_name_norm, e)

    if not pipeline and not settings.business_pipeline_uc_fallback_on_get:
        out = {
            "found": False,
            "message": (
                f"No upstream process in Firestore cache for '{table_name}'. "
                "Run scheduled or manual lineage extraction to populate pipeline metadata."
            ),
            "_meta": {"read_mode": "firestore_only", "uc_fallback_disabled": True},
        }
        redis_set_pipeline(datasource, conn_id, table_name, out)
        return out

    if not pipeline and not _datasource_supports_uc_pipeline(datasource) and not _is_bigquery_datasource(
        datasource
    ):
        out = {
            "found": False,
            "message": (
                f"No upstream process metadata for '{table_name}' on {datasource}. "
                "Pipeline discovery is supported for Databricks and BigQuery."
            ),
            "_meta": {"read_mode": "unsupported_datasource", "datasource": (datasource or "").strip().lower()},
        }
        redis_set_pipeline(datasource, conn_id, table_name, out)
        return out

    if not pipeline and _is_bigquery_datasource(datasource):
        out = {
            "found": False,
            "message": (
                f"No BigQuery job or scheduled query found that recently wrote to '{table_name}'. "
                "Run table lineage refresh or widen jobs_lookback_days on the connection."
            ),
            "_meta": {"read_mode": "bq_empty", "datasource": (datasource or "").strip().lower()},
        }
        redis_set_pipeline(datasource, conn_id, table_name, out)
        return out

    if not pipeline:
        logger.info("[Orchestration] Cache miss for %s. Querying Unity Catalog fallback...", table_name)
        from app.services.lineage_service import LineageService

        if not conn_id or conn_id == "default":
            from app.services.dashboard_lineage_service import DashboardLineageService

            conn_id = DashboardLineageService()._get_best_connection_id()

        service = LineageService(datasource, conn_id)
        pipeline = service.get_upstream_pipeline(table_name)
        if pipeline:
            lineage_sync_service.save_technical_lineage(table_name, {"pipeline": pipeline})

    if not pipeline:
        out = {
            "found": False,
            "message": f"No upstream process identified for '{table_name}' in cache or Unity Catalog.",
        }
        redis_set_pipeline(datasource, conn_id, table_name, out)
        return out

    out = {
        "found": True,
        **pipeline,
        "downstream_pipelines": lineage_cache.get("downstream_pipelines", []),
        "_meta": {"read_mode": "firestore"},
    }
    redis_set_pipeline(datasource, conn_id, table_name, out)
    return out


def resolve_business_impact(
    *,
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
) -> dict[str, Any]:
    table_name = (table_name or "").lower().strip()
    cached = redis_get_business_impact(datasource, connection_id, table_name)
    fresh = build_business_impact_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )
    if cached is not None:
        # Redis may hold a pre-extraction or partial payload after Firestore was populated.
        if _impact_freshness_score(fresh) > _impact_freshness_score(cached):
            redis_delete_business_impact(datasource, connection_id, table_name)
            meta = dict(fresh.get("_meta") or {})
            meta["read_mode"] = "firestore_refresh"
            meta["supersedes_stale_redis"] = True
            fresh["_meta"] = meta
            redis_set_business_impact(datasource, connection_id, table_name, fresh)
            return fresh
        meta = dict(cached.get("_meta") or {})
        meta["read_mode"] = "redis"
        cached["_meta"] = meta
        return cached
    meta = dict(fresh.get("_meta") or {})
    meta["read_mode"] = meta.get("read_mode") or "firestore"
    fresh["_meta"] = meta
    redis_set_business_impact(datasource, connection_id, table_name, fresh)
    return fresh


def resolve_pipeline(
    *,
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
) -> dict[str, Any]:
    cached = redis_get_pipeline(datasource, connection_id, table_name)
    if cached is not None:
        meta = dict(cached.get("_meta") or {})
        meta["read_mode"] = "redis"
        cached["_meta"] = meta
        return cached
    return build_pipeline_payload(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )


def warm_business_tabs_redis(
    *,
    datasource: str,
    table_name: str,
    connection_id: Optional[str] = None,
) -> None:
    """Materialize impact + pipeline JSON into Redis after lineage refresh."""
    try:
        impact = build_business_impact_payload(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
        impact["_meta"] = dict(impact.get("_meta") or {})
        impact["_meta"]["read_mode"] = "warmup"
        redis_set_business_impact(datasource, connection_id, table_name, impact)
    except Exception as e:
        logger.warning("[warmup] business impact redis failed table=%s: %s", table_name, e)
    try:
        pipe = build_pipeline_payload(
            datasource=datasource,
            table_name=table_name,
            connection_id=connection_id,
        )
        pipe["_meta"] = dict(pipe.get("_meta") or {})
        pipe["_meta"]["read_mode"] = "warmup"
        redis_set_pipeline(datasource, connection_id, table_name, pipe)
    except Exception as e:
        logger.warning("[warmup] pipeline redis failed table=%s: %s", table_name, e)
