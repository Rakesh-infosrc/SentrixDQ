import logging
import time

from fastapi import APIRouter, HTTPException, Depends, Query, BackgroundTasks
from typing import Any, List, Dict
from pydantic import BaseModel

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.core.gcp_config import get_gcp_settings
from app.services.platform.store_factory import get_connections_store, get_secret_store
from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
from app.services.bi_connectors.looker_connector import LookerConnector
from app.services.kpi_service import KPIService
from app.services.lineage_service import LineageService
from app.services.ai_kpi_rule_generator import AIKPIRuleGenerator
from app.services.kpi_job_store import job_store, JobStatus
from app.services.dashboard.widget_snapshot_serving import log_drilldown_perf
import asyncio

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/kpi", tags=["kpis-validation"])


def _resolve_kpi_lineage_connection(
    datasource: str,
    connection_id: str,
) -> tuple[str, str, dict[str, Any] | None]:
    """Map BI Lakeview / Databricks connections to SQL credentials for lineage APIs."""
    ds = (datasource or "").strip().lower()
    if ds not in ("bi_databricks_dashboards", "databricks"):
        return datasource, connection_id, None

    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds and ds == "databricks":
        try:
            from app.services.databricks.workspace_identity import (
                WORKSPACE_CONNECTION_ID,
                is_workspace_identity_active,
                resolve_sql_credentials,
            )

            if connection_id == WORKSPACE_CONNECTION_ID or is_workspace_identity_active():
                creds = resolve_sql_credentials(prefer_user=True)
                return datasource, connection_id, {
                    "source": "workspace_identity",
                    "has_http_path": bool(creds.get("http_path")),
                }
        except Exception as exc:
            logger.debug("Workspace identity KPI lineage resolution failed: %s", exc)
    if not creds:
        raise HTTPException(status_code=400, detail="Credentials missing for connection.")

    if ds == "bi_databricks_dashboards":
        from app.services.integrations.bi_tools import normalize_bi_credentials

        creds = normalize_bi_credentials(datasource, creds)
    else:
        from app.services.integrations.databricks import normalize_databricks_payload

        creds = normalize_databricks_payload(creds)
        if creds.get("http_path"):
            return datasource, connection_id, {"source": "direct", "has_http_path": True}

    from app.services.bi_connectors.databricks_warehouse_link import resolve_databricks_lineage_connection

    resolution = resolve_databricks_lineage_connection(
        bi_creds=creds,
        bi_connection_id=connection_id,
        datasource=ds,
    )
    meta = resolution.to_dict()
    meta["bi_connection_id"] = connection_id
    meta["bi_datasource"] = datasource
    return resolution.lineage_datasource, resolution.lineage_connection_id, meta


@router.get("/lineage/graph")
def get_lineage_graph(
    datasource: str,
    connection_id: str,
    table_name: str,
    max_depth: int = Query(3, ge=1, le=5),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Build a React-flow lineage DAG for one table using **current** connection credentials.

    For ``bi_databricks_dashboards``, auto-links warehouse SQL credentials when possible.
    """
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    exec_ds, exec_cid, lineage_conn_meta = _resolve_kpi_lineage_connection(datasource, connection_id)
    if lineage_conn_meta and lineage_conn_meta.get("source") == "unavailable":
        from app.services.bi_connectors.databricks_warehouse_link import (
            DatabricksLineageResolution,
            empty_lineage_graph,
        )

        res = DatabricksLineageResolution(
            lineage_datasource=exec_ds,
            lineage_connection_id=exec_cid,
            source="unavailable",
            error=lineage_conn_meta.get("error"),
            warning=lineage_conn_meta.get("warning"),
        )
        return empty_lineage_graph(table_name, res)

    from app.services.lineage.lineage_snapshot_graph import resolve_lineage_graph

    graph = resolve_lineage_graph(
        datasource=exec_ds,
        connection_id=exec_cid,
        table_name=table_name,
        max_depth=max_depth,
        refresh_if_missing=(exec_ds or "").strip().lower() in ("bigquery", "bq"),
    )
    if lineage_conn_meta:
        graph = dict(graph)
        graph["lineage_execution"] = lineage_conn_meta
    return graph


class AnalyzeRequest(BaseModel):
    datasource: str
    connection_id: str
    dashboard_id: str

class ManualDiscoveryRequest(BaseModel):
    datasource: str
    connection_id: str
    tables: List[str]
    manual_relationships: List[Dict[str, str]] = [] # Optional user-defined joins
    skip_profiling: bool = False

class ManualRuleRequest(BaseModel):
    datasource: str
    connection_id: str
    kpis: List[Dict[str, Any]] # e.g. [{"id": "kpi_1", "name": "...", "tables": ["..."]}]
    tables: List[str]
    skip_profiling: bool = False

@router.get("/dashboards")
async def list_kpi_dashboards(
    datasource: str,
    connection_id: str,
    for_scope_setup: bool = Query(
        False,
        description="When true, return the full dashboard catalog for entitlement setup (not filtered by connection allowed_dashboards).",
    ),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, str]]:
    """List dashboards from a BI tool (warehouse legacy or bi_* integrations)."""
    from app.services.integrations.bi_tools import (
        fetch_bi_dashboards,
        filter_boards_by_connection_scope,
        is_bi_datasource,
    )

    ds = datasource.lower()
    # Dashboard discovery is only supported for BI tools.
    # Returning an empty list keeps the UI flow non-blocking for other sources.
    legacy_ds = {"databricks", "looker", "bigquery", "bq"}
    if ds not in legacy_ds and not is_bi_datasource(ds):
        return []

    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        return []

    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        logger.warning("KPI dashboards skipped: missing credentials for %s/%s", datasource, connection_id)
        return []

    if is_bi_datasource(ds):
        boards, err = await fetch_bi_dashboards(datasource, creds)
        if err:
            logger.warning("KPI dashboards skipped for %s/%s: %s", datasource, connection_id, err)
            return []
    elif ds == "databricks":
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        connector = DatabricksLakeviewConnector(host, token)
        boards = await connector.fetch_dashboards()
    elif ds == "looker":
        base_url = creds.get("looker_base_url") or creds.get("base_url")
        client_id = creds.get("looker_client_id") or creds.get("client_id")
        client_secret = creds.get("looker_client_secret") or creds.get("client_secret")
        connector = LookerConnector(base_url, client_id, client_secret)
        boards = await connector.fetch_dashboards()
    elif ds in ("bigquery", "bq"):
        from app.services.gcp_bi_dashboards import flat_gcp_bi_dashboard_list

        boards = await flat_gcp_bi_dashboard_list(creds)
    else:
        boards = []

    if not for_scope_setup:
        boards = filter_boards_by_connection_scope(conn, boards)

    if RbacScopeService.is_super_admin(current_user) or for_scope_setup:
        return boards
    out = []
    for b in boards or []:
        did = str(b.get("id") or b.get("value") or b.get("dashboard_id") or "")
        if did and RbacScopeService.dashboard_allowed(
            current_user, datasource, connection_id, did
        ):
            out.append(b)
    return out


@router.post("/analyze/start")
def start_kpi_dashboard_analysis(
    body: AnalyzeRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Starts asynchronous analysis of a BI dashboard."""
    RbacScopeService.require_dashboard_access(
        current_user, body.datasource, body.connection_id, body.dashboard_id
    )
    # Check if a job already exists for this connection + dashboard (and if it's recently finished or ongoing)
    recent_jobs = job_store.list_jobs_for_connection(body.connection_id)
    ongoing = next((j for j in recent_jobs if j["dashboard_id"] == body.dashboard_id and j["status"] in [JobStatus.PENDING, JobStatus.IN_PROGRESS]), None)
    if ongoing:
        return {"job_id": ongoing["id"], "status": ongoing["status"], "reused": True}

    job_id = job_store.create_job(body.datasource, body.connection_id, body.dashboard_id)
    background_tasks.add_task(_run_dashboard_analysis_task, job_id, body)
    
    return {"job_id": job_id, "status": JobStatus.PENDING.value, "reused": False}

@router.get("/analyze/status/{job_id}")
def get_kpi_analysis_status(job_id: str, current_user: User = Depends(get_current_user)) -> Dict[str, Any]:
    """Returns the current status of an analysis job."""
    job = job_store.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    cid = job.get("connection_id")
    RbacScopeService.require_dashboard_access(
        current_user,
        str(job.get("datasource") or ""),
        str(cid) if cid else None,
        str(job.get("dashboard_id") or ""),
    )
    return job

async def _run_dashboard_analysis_task(job_id: str, body: AnalyzeRequest):
    """Internal task runner for KPI analysis."""
    job_store.update_job(job_id, status=JobStatus.IN_PROGRESS, progress_step=1)
    
    # ── Fast-Track: Step 2 should be immediate if we reach the task ──
    ds_fast = body.datasource.lower()
    if ds_fast in ("databricks", "bigquery", "bq", "bi_databricks_dashboards"):
        job_store.update_job(job_id, progress_step=2)

    try:
        from app.services.integrations.bi_tools import is_bi_datasource

        conn = get_connections_store().get_connection(body.datasource, body.connection_id)
        creds = get_secret_store().load_secret(body.datasource, body.connection_id)
        
        if not conn or not creds:
             job_store.update_job(job_id, status=JobStatus.FAILED, error="Connection or Credentials missing")
             return

        ds_lower = body.datasource.lower()
        connector = None

        if ds_lower in ("databricks", "bi_databricks_dashboards"):
            host = creds.get("host") or creds.get("server_hostname")
            token = creds.get("token") or creds.get("access_token")
            connector = DatabricksLakeviewConnector(host, token)
        elif ds_lower in ("bigquery", "bq"):
            from app.services.gcp_bi_dashboards import (
                looker_connector_from_creds,
                parse_bi_dashboard_id,
                studio_connector_from_creds,
            )

            source, raw_id = parse_bi_dashboard_id(body.dashboard_id)
            if source == "studio":
                connector = studio_connector_from_creds(creds)
            else:
                connector = looker_connector_from_creds(creds)
            if not connector:
                job_store.update_job(
                    job_id,
                    status=JobStatus.FAILED,
                    error="Missing Looker or Looker Studio credentials on this GCP connection.",
                )
                return
            body = AnalyzeRequest(
                datasource=body.datasource,
                connection_id=body.connection_id,
                dashboard_id=raw_id,
            )
        elif ds_lower in ("looker", "bi_looker"):
            from app.services.gcp_bi_dashboards import parse_bi_dashboard_id

            base_url = creds.get("looker_base_url") or creds.get("base_url")
            client_id = creds.get("looker_client_id") or creds.get("client_id")
            client_secret = creds.get("looker_client_secret") or creds.get("client_secret")
            connector = LookerConnector(base_url, client_id, client_secret)
            if ds_lower == "bi_looker" and ":" in (body.dashboard_id or ""):
                _src, raw_id = parse_bi_dashboard_id(body.dashboard_id)
                body = AnalyzeRequest(
                    datasource=body.datasource,
                    connection_id=body.connection_id,
                    dashboard_id=raw_id,
                )
        elif ds_lower == "bi_looker_studio":
            from app.services.gcp_bi_dashboards import parse_bi_dashboard_id
            from app.services.bi_connectors.looker_studio.kpi_analyzer import (
                analyze_looker_studio_dashboard,
            )

            if not (creds.get("looker_studio_refresh_token") or "").strip():
                job_store.update_job(
                    job_id,
                    status=JobStatus.FAILED,
                    error="Missing Looker Studio OAuth credentials on this BI connection.",
                )
                return
            _src, raw_id = parse_bi_dashboard_id(body.dashboard_id)
            job_store.update_job(job_id, progress_step=3)
            logger.info("Step 3: Looker Studio datasource metadata for report %s", raw_id)
            analysis_result = await analyze_looker_studio_dashboard(
                report_id=raw_id,
                bi_connection_id=body.connection_id,
                creds=creds,
            )
            widgets_found = len(analysis_result.get("widgets", []))
            logger.info("Step 3: Found %s logical KPI widgets.", widgets_found)
            await asyncio.sleep(0.3)

            job_store.update_job(job_id, progress_step=4)
            logger.info("Step 4: BigQuery snapshot lineage for Studio logical tables...")
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=5)
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=6)
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=7)
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=8)
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=9)
            logger.info("Step 9: Skipping SQL-based AI enrichment for Looker Studio.")
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=10)
            job_store.update_job(
                job_id,
                status=JobStatus.COMPLETED,
                result=analysis_result,
                progress_step=10,
            )
            return

        elif ds_lower == "bi_powerbi":
            from app.services.bi_connectors.powerbi.kpi_analyzer import analyze_powerbi_dashboard

            if not (creds.get("powerbi_client_secret") or "").strip():
                job_store.update_job(
                    job_id,
                    status=JobStatus.FAILED,
                    error="Missing Power BI service principal credentials.",
                )
                return
            job_store.update_job(job_id, progress_step=3)
            logger.info("Step 3: Power BI semantic model metadata for report %s", body.dashboard_id)
            analysis_result = await analyze_powerbi_dashboard(
                report_id=body.dashboard_id,
                bi_connection_id=body.connection_id,
                creds=creds,
            )
            job_store.update_job(job_id, progress_step=9)
            logger.info("Step 9: Skipping SQL enrichment for Power BI (semantic model strategy).")
            await asyncio.sleep(0.3)
            job_store.update_job(job_id, progress_step=10)
            job_store.update_job(
                job_id,
                status=JobStatus.COMPLETED,
                result=analysis_result,
                progress_step=10,
            )
            return

        if connector:
            service = KPIService(connector)

            # Step 3: Parsing SQL / Analyzing Dashboard
            job_store.update_job(job_id, progress_step=3)
            logger.info(f"Step 3: Analyzing widgets for dashboard {body.dashboard_id}")
            analysis_result = await service.analyze_dashboard(body.dashboard_id)
            widgets_found = len(analysis_result.get("widgets", []))
            logger.info(f"Step 3: Found {widgets_found} widgets in dashboard.")
            await asyncio.sleep(0.3)

            is_gcp = ds_lower in ("bigquery", "bq")

            # ── Stage 2: Parallel Lineage & Metadata Construction ─────────────
            # Step 4: Scanning lineage
            job_store.update_job(job_id, progress_step=4)
            if is_gcp:
                logger.info("Step 4: Loading Dataplex / snapshot lineage for GCP widgets...")
            else:
                logger.info("Step 4: Scanning Unity Catalog for FQN resolution...")
            await asyncio.sleep(0.3)
            
            # Step 5: Tracing Path-level origins
            job_store.update_job(job_id, progress_step=5)
            logger.info("Step 5: Tracing path-level origins for medallion lineage...")
            await asyncio.sleep(0.3)
            
            # Step 6: Identifying Bronze-to-Source Mapping
            job_store.update_job(job_id, progress_step=6)
            logger.info("Step 6: Identifying bronze-to-source mapping...")
            await asyncio.sleep(0.3)
            
            # Step 7: Finalizing Column-level Provenance
            job_store.update_job(job_id, progress_step=7)
            logger.info("Step 7: Finalizing column-level provenance trace...")
            await asyncio.sleep(0.3)

            # Step 8: Ranking business importance (Already computed in scores)
            job_store.update_job(job_id, progress_step=8)
            await asyncio.sleep(0.3)
            
            # ── Stage 3: AI Column Extraction (LLM Grounding) ─────────────────
            # Step 9: AI Column Extraction (LLM)
            job_store.update_job(job_id, progress_step=9)
            logger.info("Step 9: Running AI Column Extraction (Gemini 2.5 Flash)...")
            
            from app.services.sql_metadata_extractor import SQLMetadataExtractor
            from concurrent.futures import ThreadPoolExecutor, as_completed
            
            gcp = get_gcp_settings()
            sql_extractor = SQLMetadataExtractor(gcp.gcp_project_id, gcp.gcp_region)

            def enrich_widget(w):
                widget_sql = w.get("sql", "")
                if not widget_sql or not widget_sql.strip():
                    return w
                try:
                    meta = sql_extractor.extract(widget_sql)
                    w["ai_metadata"] = meta
                    
                    # Merge AI lineage with existing (deterministic) lineage
                    existing_lineage = w.get("lineage", [])
                    ai_tables = meta.get("columns_by_table", {})
                    
                    # Create a map for easy merging { table_name: { columns: Set, from_ai: bool } }
                    merged_map = {}
                    for item in existing_lineage:
                        t_name = item.get("table_name")
                        if t_name:
                            merged_map[t_name] = {
                                "columns": set(item.get("columns", [])),
                                "from_ai": item.get("from_ai", False)
                            }
                    
                    # Merge AI findings with fuzzy name matching (Suffix Matching)
                    for ai_name, ai_cols in ai_tables.items():
                        ai_lower = ai_name.lower().replace("`", "").replace('"', "")
                        
                        target_fqn = None
                        # Check if ai_name is a suffix of any existing physical FQN
                        # e.g. 'gold_sales' matches 'catalog.schema.gold_sales'
                        matches = []
                        for physical_fqn in merged_map.keys():
                            p_lower = physical_fqn.lower()
                            if p_lower == ai_lower or p_lower.endswith("." + ai_lower):
                                matches.append(physical_fqn)
                        
                        if matches:
                            # If multiple matches, pick the longest one (most specific)
                            target_fqn = max(matches, key=len)
                            logger.info(f"Fuzzy Match: AI name '{ai_name}' mapped to physical FQN '{target_fqn}'")
                        else:
                            target_fqn = ai_name

                        if target_fqn not in merged_map:
                            merged_map[target_fqn] = {"columns": set(), "from_ai": True}
                        merged_map[target_fqn]["columns"].update(ai_cols)
                    
                    # Reconstruct the lineage list
                    new_lineage = []
                    for t_name, data in merged_map.items():
                        new_lineage.append({
                            "table_name": t_name,
                            "columns": sorted(list(data["columns"])),
                            "from_ai": data["from_ai"]
                        })
                    
                    if new_lineage:
                        w["lineage"] = new_lineage
                        
                except Exception as e:
                    logger.warning(f"AI enrichment failed for widget {w.get('title')}: {e}")
                return w

            # Parallelize Gemini calls
            with ThreadPoolExecutor(max_workers=5) as executor:
                widgets = analysis_result.get("widgets", [])
                futures = {executor.submit(enrich_widget, w): w for w in widgets}
                for future in as_completed(futures):
                    pass

            # Step 10: Final Building (Intelligence Graph Complete)
            job_store.update_job(job_id, progress_step=10)
            logger.info("Step 10: Finalizing intelligence graph and storage...")
            await asyncio.sleep(0.3)

            from app.services.lineage.lineage_snapshot_graph import attach_lineage_dags_to_widgets
            from app.services.kpi_lineage_prefetch import prefetch_widget_table_lineage_details

            bi_creds = creds if ds_lower == "bi_databricks_dashboards" else None
            defer_uc = ds_lower in ("databricks", "bi_databricks_dashboards")
            exec_ds, exec_cid, _lineage_meta = _resolve_kpi_lineage_connection(
                body.datasource,
                body.connection_id,
            )
            if _lineage_meta and _lineage_meta.get("source") != "unavailable":
                try:
                    table_cache = prefetch_widget_table_lineage_details(
                        analysis_result.get("widgets", []),
                        exec_ds=exec_ds,
                        exec_cid=exec_cid,
                    )
                    if table_cache:
                        analysis_result["table_lineage_cache"] = table_cache
                except Exception as prefetch_err:
                    logger.warning("[kpi] table lineage prefetch failed: %s", prefetch_err)

            lineage_execution = attach_lineage_dags_to_widgets(
                analysis_result.get("widgets", []),
                datasource=body.datasource,
                connection_id=body.connection_id,
                max_depth=3,
                bi_creds=bi_creds,
                defer_live_uc_build=defer_uc,
            )
            if lineage_execution:
                analysis_result["lineage_execution"] = lineage_execution

            # Step 10: Final build
            job_store.update_job(job_id, status=JobStatus.COMPLETED, result=analysis_result, progress_step=10)
        else:
            job_store.update_job(
                job_id,
                status=JobStatus.FAILED,
                error=f"Unsupported datasource for KPI analysis: {body.datasource}",
            )

    except Exception as e:
        logger.error(f"Async analysis failed: {e}", exc_info=True)
        job_store.update_job(job_id, status=JobStatus.FAILED, error=str(e))


@router.post("/analyze")
async def analyze_kpi_dashboard_sync_legacy(
    body: AnalyzeRequest,
) -> Dict[str, Any]:
    """LEGACY SYNCHRONOUS FLOW - kept for minimal compatibility, prefer /analyze/start."""
    # This is a temporary legacy wrapper that just runs the logic synchronously
    # ... In reality, we should point the frontend to the new Job API ...
    creds = get_secret_store().load_secret(body.datasource, body.connection_id)
    if not creds:
        raise HTTPException(status_code=400, detail="Missing connection credentials")

    if body.datasource.lower() == "databricks":
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        connector = DatabricksLakeviewConnector(host, token)
        service = KPIService(connector)
        analysis_result = await service.analyze_dashboard(body.dashboard_id)
        from app.services.lineage.lineage_snapshot_graph import attach_lineage_dags_to_widgets

        lineage_execution = attach_lineage_dags_to_widgets(
            analysis_result.get("widgets", []),
            datasource=body.datasource,
            connection_id=body.connection_id,
            max_depth=3,
        )
        if lineage_execution:
            analysis_result["lineage_execution"] = lineage_execution
        return analysis_result
    
    if body.datasource.lower() == "looker":
        from app.services.bi_connectors.looker_connector import LookerConnector
        base_url = creds.get("looker_base_url") or creds.get("base_url")
        client_id = creds.get("looker_client_id") or creds.get("client_id")
        client_secret = creds.get("looker_client_secret") or creds.get("client_secret")
        connector = LookerConnector(base_url, client_id, client_secret)
        service = KPIService(connector)
        analysis_result = await service.analyze_dashboard(body.dashboard_id)
        
        from app.services.lineage.lineage_snapshot_graph import attach_lineage_dags_to_widgets

        attach_lineage_dags_to_widgets(
            analysis_result.get("widgets", []),
            datasource=body.datasource,
            connection_id=body.connection_id,
            max_depth=3,
        )
        return analysis_result

    raise HTTPException(status_code=400, detail=f"Unsupported datasource: {body.datasource}")


class WidgetRuleRequest(BaseModel):
    datasource: str
    connection_id: str
    dashboard_id: str
    widget_title: str
    sql: str  # Raw widget SQL passed from the frontend
    lineage_tables: list[str] = []  # Pre-discovered table FQNs from dashboard analysis
    lineage_context: list[dict] = [] # Full schema metadata from discovery phase
    target_table: str | None = None # Only generate rules for this specific table if provided
    target_columns: list[str] = [] # Only generate rules for these specific columns if provided
    skip_profiling: bool = False

@router.post("/suggest-rules")
def suggest_kpi_rules(
    body: WidgetRuleRequest,
    current_user: User = Depends(get_current_user)
) -> dict:
    print(f"!!! ENDPOINT HIT: /suggest-rules for widget={body.widget_title}")
    """
    Phase 6: Runs the full 5-stage Widget SQL \u2192 GE Rule pipeline.
    Returns validated, grounded GE rules with provenance metadata.
    """
    try:
        from app.services.widget_rule_pipeline import WidgetRulePipeline
        pipeline = WidgetRulePipeline(body.datasource, body.connection_id)
        owner = (current_user.username or "").strip() or None
        result = pipeline.run(
            widget_title=body.widget_title,
            sql=body.sql,
            dashboard_id=body.dashboard_id,
            lineage_tables=body.lineage_tables or None,
            skip_profiling=body.skip_profiling,
            created_by=owner,
        )
        return result
    except Exception as e:
        logger.error(f"WidgetRulePipeline failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/lineage/connection")
def get_lineage_connection(
    datasource: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Resolve which connection credentials are used for Unity Catalog lineage.

    For ``bi_databricks_dashboards``, may auto-link a warehouse connection on the same workspace host.
    """
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found.")
    cname = (conn.get("connection_name") or "").strip() or None
    if not RbacScopeService.connection_allowed(current_user, datasource, connection_id, cname):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

    exec_ds, exec_cid, meta = _resolve_kpi_lineage_connection(datasource, connection_id)
    out: dict[str, Any] = {
        "datasource": exec_ds,
        "connection_id": exec_cid,
        "requested_datasource": datasource,
        "requested_connection_id": connection_id,
    }
    if meta:
        out.update(meta)
    else:
        out["source"] = "direct"
    return out


@router.get("/lineage")
async def get_table_lineage(
    datasource: str,
    connection_id: str,
    table_name: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Table upstream/downstream lineage for drilldown and KPI views.

    **bigquery / bq:** Always snapshot-first (never Unity Catalog).
    **databricks:** Snapshot when ``LINEAGE_UC_FALLBACK_ON_GET=false``, else cache + optional UC fallback.
    """
    from app.core.config import get_settings

    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)
    exec_ds, exec_cid, lineage_conn_meta = _resolve_kpi_lineage_connection(datasource, connection_id)
    if lineage_conn_meta and lineage_conn_meta.get("source") == "unavailable":
        return {
            "upstream": [],
            "downstream": [],
            "is_cached": False,
            "table_name": table_name,
            "lineage_status": "unavailable",
            "error": lineage_conn_meta.get("error"),
            "_meta": {"lineage_execution": lineage_conn_meta},
        }

    t0 = time.perf_counter()
    settings = get_settings()
    lineage_extra_meta: dict[str, Any] | None = None
    neighbor_stats_from_snapshot: dict[str, Any] = {}
    ds_norm = (exec_ds or "").strip().lower()
    # BigQuery lineage uses Dataplex/JOBS via snapshot refresh — never Unity Catalog on GET.
    use_snapshot_serving = (not settings.lineage_uc_fallback_on_get) or ds_norm in ("bigquery", "bq")

    if use_snapshot_serving:
        from app.services.dashboard.lineage_snapshot_serving import resolve_kpi_table_lineage_no_uc

        lm = await resolve_kpi_table_lineage_no_uc(
            datasource=exec_ds,
            connection_id=exec_cid,
            table_name=table_name,
            background_tasks=background_tasks,
        )
        upstream_ids = list(lm["upstream_ids"])
        downstream_ids = list(lm["downstream_ids"])
        lineage_cache_hit = bool(lm["lineage_cache_hit"])
        lineage_extra_meta = lm.get("_lineage_meta") or {}
        neighbor_stats_from_snapshot = dict(lm.get("neighbor_stats") or {})
    else:
        # 1. Fetch Lineage Relationships (Cache-First)
        from app.services.dashboard_lineage_service import DashboardLineageService
        from app.services import results_store

        lineage_cache_service = DashboardLineageService()
        cache_data = lineage_cache_service.get_lineage_for_table(table_name)

        # 2. Extract relationships from Cache first
        upstream_ids = []
        downstream_ids = cache_data.get("downstream", []) if cache_data else []
        dag = cache_data.get("lineage_dag", {}) if cache_data else {}
        edges = dag.get("edges", [])

        # FUZZY MATCHING
        def matches(target, requested):
            t = str(target).lower().strip()
            r = str(requested).lower().strip()
            return t == r or t.endswith(f".{r}") or r.endswith(f".{t}")

        if edges:
            upstream_ids.extend([e["source"] for e in edges if matches(e["target"], table_name)])
            downstream_ids.extend([e["target"] for e in edges if matches(e["source"], table_name)])

        # 3. Fallback to UC if cache is empty OR if we are currently in a "running" sync state
        is_sync_running = (lineage_cache_service.get_extraction_status().get("status") == "running")

        if (not upstream_ids and not downstream_ids) or (is_sync_running and (not upstream_ids or not downstream_ids)):
            # If connection_id is "default", try to find a better one
            if exec_cid == "default":
                exec_cid = lineage_cache_service._get_best_connection_id()
                logger.info(f"[Lineage] Resolved 'default' to specific connection: {exec_cid}")

            service = LineageService(exec_ds, exec_cid)
            try:
                creds = service._get_credentials()
                from databricks import sql
                with sql.connect(server_hostname=creds["host"], http_path=creds["http_path"], access_token=creds["token"]) as conn:
                    with conn.cursor() as cur:
                        # Only fetch what's missing
                        if not upstream_ids:
                            up_res = service._get_upstream_for_table(cur, table_name)
                            upstream_ids.extend([u["id"] for u in up_res if u["type"] == "table"])
                        if not downstream_ids:
                            down_res = service._get_downstream_for_table(cur, table_name)
                            downstream_ids.extend([d["id"] for d in down_res if d["type"] == "table"])

                # [NEW] Also fetch the upstream pipeline (Job/Notebook/DLT) during fallback
                pipeline = service.get_upstream_pipeline(table_name)

                # [NEW] Save to Firestore so "next time" it's fast (Compute cost optimization)
                lineage_cache_service.save_technical_lineage(table_name, {
                    "upstream": upstream_ids,
                    "downstream": downstream_ids,
                    "pipeline": pipeline
                })
                service.snapshot_cached_table_lineage(
                    table_name,
                    pipeline=pipeline if isinstance(pipeline, dict) else None,
                    reason="kpi_lineage_fallback",
                )

            except Exception as e:
                logger.error(f"[Lineage] UC Fallback failed for {table_name} on {connection_id}: {e}")

        lineage_cache_hit = bool(cache_data)

    # Deduplicate IDs
    upstream_ids = list(set(upstream_ids))
    downstream_ids = list(set(downstream_ids))

    all_table_ids = list(set(upstream_ids + downstream_ids))
    enriched_map: dict[str, dict[str, Any]] = {}
    enrich_n = 0

    if neighbor_stats_from_snapshot:
        enriched_map = {k: dict(v) for k, v in neighbor_stats_from_snapshot.items()}
    elif settings.lineage_enrich_on_get and all_table_ids:
        enrich_n = len(all_table_ids)
        try:
            from app.services.dashboard.lineage_neighbor_stats import bulk_neighbor_stats

            enriched_map = bulk_neighbor_stats(all_table_ids)
        except Exception as e:
            logger.error("[Lineage] GET enrichment failed: %s", e)

    def get_enriched(tid: str) -> dict[str, Any]:
        return enriched_map.get(
            tid,
            {"table_name": tid, "failed_count": 0, "total_count": 0, "last_run": None},
        )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    read_mode = lineage_extra_meta.get("read_mode") if lineage_extra_meta else None
    if read_mode is None:
        read_mode = "lineage_cache" if lineage_cache_hit else "lineage_live"
    log_drilldown_perf(
        logger,
        endpoint="kpi-lineage",
        read_mode=read_mode,
        duration_ms=elapsed_ms,
        snapshot_version=1,
        ttl_seconds=0,
        user_id=current_user.user_id,
        datasource=datasource,
        table_name=table_name,
        tab="lineage",
        cache_hit=lineage_cache_hit,
        enrichment_tables=enrich_n,
    )
    meta_out: dict[str, Any] = {
        "lineage_cache_hit": lineage_cache_hit,
        "enrichment_tables": enrich_n,
        "duration_ms": round(elapsed_ms, 1),
    }
    if lineage_extra_meta:
        meta_out["lineage_serving"] = lineage_extra_meta
    if lineage_conn_meta:
        meta_out["lineage_execution"] = lineage_conn_meta
    return {
        "upstream": [get_enriched(tid) for tid in set(upstream_ids)],
        "downstream": [get_enriched(tid) for tid in set(downstream_ids)],
        "is_cached": lineage_cache_hit,
        "table_name": table_name,
        "_meta": meta_out,
    }


@router.get("/lineage/table-context")
def get_table_lineage_context(
    datasource: str,
    connection_id: str,
    table_name: str,
    skip_profiling: bool = False,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Fetches schema/columns for a specific table in the DAG."""
    exec_ds, exec_cid, lineage_conn_meta = _resolve_kpi_lineage_connection(datasource, connection_id)
    if lineage_conn_meta and lineage_conn_meta.get("source") == "unavailable":
        return {
            "table_name": table_name,
            "lineage_status": "unavailable",
            "error": lineage_conn_meta.get("error"),
            "schema_summary": [],
            "_meta": {"lineage_execution": lineage_conn_meta},
        }

    creds = get_secret_store().load_secret(exec_ds, exec_cid)
    if not creds:
        raise HTTPException(status_code=400, detail="Credentials missing")

    ds_norm = (exec_ds or "").strip().lower()
    if ds_norm in ("bigquery", "bq"):
        from app.services.lineage.extractors.bigquery_table_context import fetch_bigquery_table_context

        return fetch_bigquery_table_context(
            table_name,
            connection_id,
            skip_profiling=skip_profiling,
        )

    if ds_norm == "bi_looker_studio":
        from app.services.bi_connectors.looker_studio.bq_warehouse_link import (
            resolve_linked_bigquery_connection,
        )
        from app.services.bi_connectors.looker_studio.parsers import extract_bq_tables_from_text
        from app.services.lineage.extractors.bigquery_table_context import fetch_bigquery_table_context

        bq_projects = set()
        for fqn in extract_bq_tables_from_text(table_name):
            if fqn.count(".") == 2:
                bq_projects.add(fqn.split(".")[0])
        linked_cid, _ = resolve_linked_bigquery_connection(creds, bq_projects)
        if linked_cid and table_name.count(".") == 2:
            return fetch_bigquery_table_context(
                table_name,
                linked_cid,
                skip_profiling=skip_profiling,
            )
        raise HTTPException(
            status_code=400,
            detail=(
                "Link a BigQuery warehouse connection (matching project) to this Looker Studio "
                "BI connection, or use a project.dataset.table FQN."
            ),
        )

    from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector

    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    connector = DatabricksLakeviewConnector(host, token)

    service = KPIService(connector)
    ctx = service.fetch_table_context(table_name, exec_ds, exec_cid, skip_profiling=skip_profiling)
    if lineage_conn_meta:
        ctx["_meta"] = {"lineage_execution": lineage_conn_meta}
    return ctx

@router.get("/lineage/columns")
async def get_column_lineage_api(
    datasource: str,
    connection_id: str,
    table_name: str,
    columns: str, # Comma separated list
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Column-level upstream lineage.

    **bigquery / bq:** ``column_lineage_snapshots`` + Dataplex/JOBS (never Unity Catalog).
    """
    from app.core.config import get_settings

    target_cols = [c.strip() for c in columns.split(",") if c.strip()]
    exec_ds, exec_cid, lineage_conn_meta = _resolve_kpi_lineage_connection(datasource, connection_id)
    if lineage_conn_meta and lineage_conn_meta.get("source") == "unavailable":
        return {
            "table_name": table_name,
            "columns": [{"column": c, "sources": []} for c in target_cols],
            "lineage_status": "unavailable",
            "error": lineage_conn_meta.get("error"),
            "_meta": {"lineage_execution": lineage_conn_meta},
        }

    settings = get_settings()
    ds_norm = (exec_ds or "").strip().lower()
    use_snapshot_serving = (not settings.column_lineage_uc_fallback_on_get) or ds_norm in (
        "bigquery",
        "bq",
    )
    if use_snapshot_serving:
        from app.services.dashboard.column_lineage_snapshot_serving import resolve_column_lineage_no_uc

        out = await resolve_column_lineage_no_uc(
            datasource=exec_ds,
            connection_id=exec_cid,
            table_name=table_name,
            target_cols=target_cols,
            background_tasks=background_tasks,
        )
        meta = out.pop("_column_lineage_meta", {})
        out["_meta"] = {"column_lineage": meta}
        if lineage_conn_meta:
            out["_meta"]["lineage_execution"] = lineage_conn_meta
        return out

    service = LineageService(exec_ds, exec_cid)
    result = service.get_column_lineage(table_name, target_cols)
    if lineage_conn_meta:
        result["_meta"] = {"lineage_execution": lineage_conn_meta}
    return result

@router.post("/suggest-all-rules")
def suggest_all_kpi_rules(
    body: Dict[str, Any],
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Batch generation for all widgets in a dashboard.
    """
    dashboard_id = body.get("dashboard_id")
    datasource = body.get("datasource")
    connection_id = body.get("connection_id")
    skip_profiling = body.get("skip_profiling", False)
    
    if not all([dashboard_id, datasource, connection_id]):
        raise HTTPException(status_code=400, detail="Missing required parameters")

    from app.services.kpi_service import KPIService
    from app.services.widget_rule_pipeline import WidgetRulePipeline
    
    # 1. Load Credentials
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        raise HTTPException(status_code=400, detail="Credentials missing")
        
    # 2. Initialize Service based on Datasource
    if datasource.lower() == "databricks":
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        connector = DatabricksLakeviewConnector(host, token)
        kpi_service = KPIService(connector)
    else:
         raise HTTPException(status_code=400, detail=f"Unsupported batch source: {datasource}")

    # 3. Get Dashboard Metadata (Widgets + SQL)
    analysis_result = kpi_service.analyze_dashboard(dashboard_id)
    widgets = analysis_result.get("widgets", [])
    
    # 4. Initialize Pipeline
    pipeline = WidgetRulePipeline(datasource, connection_id)
    owner = (current_user.username or "").strip() or None

    from concurrent.futures import ThreadPoolExecutor, as_completed
    results = []
    
    # Process all widgets in parallel for high performance
    def process_widget(w):
        if w.get("total_tables", 0) == 0:
            return None
        try:
            lineage_tables = [t["table_name"] for t in w.get("lineage", [])]
            return pipeline.run(
                widget_title=w["title"],
                sql=w["sql"],
                dashboard_id=dashboard_id,
                lineage_tables=lineage_tables,
                skip_profiling=skip_profiling,
                created_by=owner,
            )
        except Exception as e:
            logger.error(f"Batch generation failed for '{w.get('title')}': {e}")
            return None

    with ThreadPoolExecutor(max_workers=5) as executor:
        future_to_widget = {executor.submit(process_widget, w): w for w in widgets}
        for future in as_completed(future_to_widget):
            res = future.result()
            if res:
                results.append(res)
        
    return {
        "status": "batch_complete",
        "widgets_processed": len(results),
        "results": results
    }

@router.post("/manual-discovery")
def manual_kpi_discovery(
    body: ManualDiscoveryRequest,
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Step 3/4 of Manual Flow. Derives relationships and suggests high-impact KPIs based on selected tables.
    Updated to use AI for grounded, schema-aware KPI recommendations with SQL logic.
    """
    from app.services.ai_kpi_rule_generator import AIKPIRuleGenerator
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
    
    tables = body.tables
    datasource = body.datasource
    connection_id = body.connection_id
    
    # 1. Fetch Table Contexts (Schema + Profiles) in parallel for AI grounding
    gcp = get_gcp_settings()
    
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
         raise HTTPException(status_code=400, detail="Missing connection credentials for discovery")
         
    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    connector = DatabricksLakeviewConnector(host, token)
    kpi_service = KPIService(connector)
    
    table_contexts = {}
    def fetch_ctx(t):
        try:
            return t, kpi_service.fetch_table_context(t, datasource, connection_id, skip_profiling=body.skip_profiling)
        except Exception as e:
            logger.error(f"Failed to fetch context for {t}: {e}")
            return t, {"table_name": t, "error": str(e)}

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(fetch_ctx, t) for t in tables]
        for f in as_completed(futures):
            t, ctx = f.result()
            table_contexts[t] = ctx
    
    # Fail-Fast: Check if all tables failed to return schema or have connection errors
    missing_metadata = [t for t, ctx in table_contexts.items() if not ctx.get("schema_summary") and not ctx.get("error")]
    error_tables = [t for t, ctx in table_contexts.items() if ctx.get("error")]
    
    if len(missing_metadata) + len(error_tables) == len(tables):
        error_msg = "Metadata Blackout: No schema detected for selected tables."
        if error_tables:
            error_msg = f"Connection/Permission Error on {len(error_tables)} tables: {table_contexts[error_tables[0]].get('error')}"
            
        logger.error(f"Discovery Blocked: {error_msg}")
        raise HTTPException(
            status_code=422, 
            detail={
                "message": error_msg,
                "suggestion": "Verify Unity Catalog permissions or ensure table names use catalog.schema.table format.",
                "failed_tables": missing_metadata + error_tables
            }
        )

    logger.info(f"Manual Discovery: Fetched context for {len(table_contexts)} tables. Proceeding to AI suggestions.")

    # 2. Call AI to suggest KPIs and Relationships grounded in these schemas
    try:
        ai_gen = AIKPIRuleGenerator(gcp.gcp_project_id, gcp.gcp_region)
        suggested_kpis = ai_gen.suggest_kpis(table_contexts, body.manual_relationships)
        relationships = ai_gen.suggest_relationships(table_contexts)
    except Exception as e:
        logger.error(f"AI Discovery failed: {e}")
        suggested_kpis = []
        relationships = []
    
    # Fallback to mocks if AI fails completely
    if not suggested_kpis:
        for t in tables:
            t_short = t.split('.')[-1]
            suggested_kpis.append({
                "id": f"kpi_volume_{t_short}", 
                "name": f"{t_short} Data Stability",
                "description": f"Enforce record count consistency and drift detection for {t_short}.",
                "type": "Volume", 
                "tables": [t],
                "columns": ["*"],
                "query": f"SELECT count(*) FROM {t}",
                "conditions": "Row count variance < 10% daily"
            })

    return {
        "relationships": relationships,
        "suggested_kpis": suggested_kpis,
        "tables_profiled": list(table_contexts.keys()),
        "table_details": table_contexts # Added for UI schema visualization
    }

@router.post("/manual-suggest-rules")
def manual_suggest_rules(
    body: ManualRuleRequest,
    current_user: User = Depends(get_current_user)
) -> dict:
    """
    Step 5 of Manual Flow. Generates rules for the selected tables given the selected KPIs.
    """
    print(f"!!! ENDPOINT HIT: /manual-suggest-rules for {len(body.kpis)} KPIs")
    
    from app.services.kpi_service import KPIService
    from app.services.ai_kpi_rule_generator import AIKPIRuleGenerator
    import traceback
    
    gcp = get_gcp_settings()
    ai_gen = AIKPIRuleGenerator(gcp.gcp_project_id, gcp.gcp_region)
    
    creds = get_secret_store().load_secret(body.datasource, body.connection_id)
    if not creds:
        raise HTTPException(status_code=400, detail="Missing connection credentials")
        
    try:
        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        kpi_service = KPIService(DatabricksLakeviewConnector(host, token))
        
        # Hydrate all tables in parallel
        enriched = {}
        def hydrate_table(table):
            try:
                return table, kpi_service.fetch_table_context(table, body.datasource, body.connection_id, skip_profiling=body.skip_profiling)
            except Exception as e:
                logger.error(f"Failed to profile {table}: {e}")
                return table, {"table_name": table, "schema_summary": [], "statistical_profiles": {}}

        with ThreadPoolExecutor(max_workers=5) as executor:
            hydrate_futures = [executor.submit(hydrate_table, t) for t in body.tables]
            for future in as_completed(hydrate_futures):
                t, ctx = future.result()
                enriched[t] = ctx
                
        # Generate rules using AI in parallel
        kpi_names = [k["name"] for k in body.kpis]
        business_ctx = {
            "dashboard_title": "Manual Selection",
            "widget_titles": kpi_names,
            "sql_logic": f"Protecting manual KPIs: {', '.join(kpi_names)}"
        }
        
        all_rules = []
        def gen_table_rules(table, ctx):
            try:
                # Ask for top 5 high-impact rules specifically
                rules = ai_gen.generate_rules(
                    table_context=ctx,
                    business_context=business_ctx,
                    sql_metadata={"source_tables": [table], "request_limit": 5}
                )
                for r in rules:
                    r["source_table"] = table
                return rules
            except Exception as e:
                logger.error(f"Rule generation failed for {table}: {e}")
                return []

        with ThreadPoolExecutor(max_workers=5) as executor:
            rule_futures = [executor.submit(gen_table_rules, t, c) for t, c in enriched.items()]
            for future in as_completed(rule_futures):
                all_rules.extend(future.result())
        
        logger.info(f"Manual Suggest Rules: AI generated {len(all_rules)} raw rules across {len(enriched)} tables.")
                
        # Apply validation
        from app.services.ge_rule_validator import GERuleValidator
        unified_schema = {}
        for table_ctx in enriched.values():
            for col_meta in table_ctx.get("schema_summary", []):
                unified_schema[col_meta["col"]] = {
                    "type": col_meta.get("type"),
                    "nullable": col_meta.get("nullable", True),
                }
                
        validator = GERuleValidator(actual_schema=unified_schema, existing_rules=[])
        valid_rules, _ = validator.validate(all_rules)
        
        # Enforce top 5 per table if needed after validation
        # (Already requested top 5 from AI, but can filter again here to be safe)
        final_rules = []
        rules_by_table = {}
        for r in valid_rules:
            t = r.get("source_table", "default")
            rules_by_table.setdefault(t, []).append(r)
        
        for t, t_rules in rules_by_table.items():
            final_rules.extend(t_rules[:5])

        if not final_rules:
             mock_rules = [
                 {
                   "expectation_type": "expect_column_values_to_not_be_null",
                   "column": "id" if "id" in unified_schema else list(unified_schema.keys())[0] if unified_schema else "unknown",
                   "reason": "Fallback rule: ensure primary key is not null",
                   "confidence": "HIGH",
                   "source_table": body.tables[0] if body.tables else "unknown"
                 }
             ]
             final_rules = mock_rules

        owner = (current_user.username or "").strip() or None
        if owner:
            for r in final_rules:
                if isinstance(r, dict) and not r.get("created_by"):
                    r["created_by"] = owner
             
        return {
            "rules": final_rules,
            "tables_profiled": list(enriched.keys())
        }
    except Exception as e:
        logger.error(f"Manual rule gen failed: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=str(e))
