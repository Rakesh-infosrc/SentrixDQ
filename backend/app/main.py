# SentrixDQ — Databricks-Native Data Quality & Observability Platform
# Author: Bijjam Rakesh Reddy | Contributors: Bijjam Rakesh Reddy & Gokulakrishnan
# Powered by Info Services (https://www.infoservices.com/)
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.api.routes_apps import router as apps_router
from app.api.routes_access import router as access_router
from app.api.routes_actions import router as actions_router
from app.api.routes_ai import router as ai_router
from app.api.routes_row_anomalies import router as row_anomalies_router
from app.api.routes_auth import router as auth_router
from app.api.routes_catalog import router as catalog_router
from app.api.routes_dashboard import router as dashboard_router
from app.api.routes_health import router as health_router
from app.api.routes_history import router as history_router
from app.api.routes_incidents import router as incidents_router
from app.api.routes_integrations_connections import router as integrations_connections_router
from app.api.routes_kpi import router as kpi_router
from app.api.routes_lakebase import router as lakebase_router
from app.api.routes_business import router as business_router
from app.api.routes_lineage import router as lineage_router
from app.api.routes_results import admin_router, execute_router, results_router
from app.api.routes_rule_execution import router as rule_execution_router
from app.api.routes_rules import router as rules_router
from app.api.routes_teams import router as teams_router
from app.api.routes_users import router as admin_users_router
from app.api.routes_workspace import router as workspace_router
from app.api.routes_rules_dynamic_sql import router as rules_dynamic_sql_router
from app.api.routes_schedule import router_scheduler as schedule_jobs_router
from app.api.routes_schedule import router_tables as schedule_tables_router
from app.api.routes_scheduler import router as scheduler_trigger_router
from app.api.routes_scoring import router as scoring_router
from app.core.config import get_settings
from app.core.paths import resolve_frontend_dist
from app.core.logging import configure_logging
from app.middleware.api_logger import ApiLoggerMiddleware
from app.telemetry import attach_telemetry_logging_filter, init_opentelemetry, shutdown_opentelemetry
from app.telemetry.correlation import CorrelationIdMiddleware


def create_app() -> FastAPI:
    settings = get_settings()

    configure_logging(settings)
    attach_telemetry_logging_filter()
    otel_started = init_opentelemetry(
        service_name=settings.service_name,
        deployment_environment=settings.environment.value,
    )

    import logging

    logger = logging.getLogger(__name__)
    logger.info("Starting SentrixDQ backend on platform: %s", settings.platform)

    app = FastAPI(
        title="SentrixDQ Control Plane API",
        version="1.0.0",
        description="SentrixDQ — Databricks-Native Data Quality & Lakebase Observability API | Powered by Info Services",
    )

    app.state.settings = settings

    frontend_dist = resolve_frontend_dist()
    frontend_index = frontend_dist / "index.html"
    app.state.frontend_dist = frontend_dist

    from app.middleware.workspace_identity import WorkspaceIdentityMiddleware

    app.add_middleware(WorkspaceIdentityMiddleware)
    app.add_middleware(ApiLoggerMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    from app.middleware.request_lineage_cache import RequestLineageCacheMiddleware
    from starlette.middleware.base import BaseHTTPMiddleware

    class _SecurityAndCacheHeadersMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            response.headers.setdefault("X-Powered-By", "Info Services (https://www.infoservices.com/)")
            response.headers.setdefault("X-SentrixDQ-Author", "Bijjam Rakesh Reddy")
            if request.url.path.startswith("/api/") or request.url.path in ("/health", "/ready"):
                response.headers.setdefault("Cache-Control", "no-store")
            return response

    app.add_middleware(_SecurityAndCacheHeadersMiddleware)
    app.add_middleware(RequestLineageCacheMiddleware)

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.cors_allow_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allow_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    if otel_started:
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(
                app,
                excluded_urls=(
                    "/health,/ready,/api/health,/api/ready,/health/ge,/api/health/ge,/health/spark,/api/health/spark,/metrics,"
                    "/docs,/openapi.json,/redoc"
                ),
            )
        except Exception as e:
            logger.warning("[otel] FastAPI instrumentation skipped: %s", e)

    @app.get("/health", tags=["health"])
    def health_root():
        return {
            "status": "ok",
            "service": "sentrixdq-backend",
            "powered_by": "Info Services (https://www.infoservices.com/)",
            "author": "Bijjam Rakesh Reddy",
        }

    @app.get("/ready", tags=["health"])
    def ready_root():
        from app.services.platform.readiness import check_readiness
        from fastapi.responses import JSONResponse

        payload = check_readiness()
        status_code = 503 if payload.get("status") == "not_ready" else 200
        return JSONResponse(status_code=status_code, content=payload)

    @app.get("/", tags=["health"], response_model=None)
    def root() -> dict[str, str] | FileResponse:
        if frontend_index.exists():
            return FileResponse(frontend_index)
        return {
            "status": "ok",
            "service": "sentrixdq-backend",
            "docs": "/docs",
            "health": "/health",
        }

    @app.exception_handler(HTTPException)
    async def _http_exception_handler(request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            message = str(detail.get("message") or detail.get("detail") or "Request failed.")
            payload = {"error": {"message": message, "details": detail}}
        else:
            payload = {"error": {"message": str(detail)}}
        headers = dict(exc.headers or {})
        origin = request.headers.get("origin")
        if origin:
            headers["Access-Control-Allow-Origin"] = origin
        return JSONResponse(status_code=exc.status_code, content=payload, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_exception_handler(request: Request, exc: RequestValidationError):
        from app.services.suggest_rules_schema import json_safe_validation_errors

        origin = request.headers.get("origin")
        headers = {"Access-Control-Allow-Origin": origin} if origin else {}
        return JSONResponse(
            status_code=422,
            headers=headers,
            content={"error": {"message": "Validation error.", "details": json_safe_validation_errors(exc.errors())}},
        )

    @app.exception_handler(Exception)
    async def _generic_exception_handler(request: Request, exc: Exception):
        import logging

        logger = logging.getLogger(__name__)
        logger.error("Global 500 Error: %s", exc, exc_info=True)
        origin = request.headers.get("origin")
        headers = {"Access-Control-Allow-Origin": origin} if origin else {}
        return JSONResponse(
            status_code=500,
            headers=headers,
            content={"error": {"message": f"Global server error: {str(exc)}"}},
        )

    # Demo API surface
    app.include_router(health_router, prefix="/api")
    app.include_router(health_router)
    app.include_router(auth_router, prefix="/api")
    app.include_router(dashboard_router, prefix="/api")
    app.include_router(apps_router, prefix="/api")
    app.include_router(integrations_connections_router, prefix="/api")
    app.include_router(workspace_router, prefix="/api")
    app.include_router(catalog_router, prefix="/api")
    app.include_router(rules_router, prefix="/api")
    app.include_router(rules_dynamic_sql_router, prefix="/api")
    app.include_router(scoring_router, prefix="/api")
    app.include_router(rule_execution_router, prefix="/api")
    app.include_router(history_router, prefix="/api")
    app.include_router(execute_router, prefix="/api")
    app.include_router(results_router, prefix="/api")
    app.include_router(admin_router, prefix="/api")
    app.include_router(ai_router, prefix="/api")
    app.include_router(actions_router, prefix="/api")
    app.include_router(incidents_router, prefix="/api")
    app.include_router(access_router, prefix="/api")
    app.include_router(teams_router, prefix="/api")
    app.include_router(admin_users_router, prefix="/api")
    app.include_router(row_anomalies_router, prefix="/api")
    app.include_router(schedule_tables_router, prefix="/api")
    app.include_router(schedule_jobs_router, prefix="/api")
    app.include_router(scheduler_trigger_router, prefix="/api")
    app.include_router(kpi_router, prefix="/api")
    app.include_router(lineage_router, prefix="/api")
    app.include_router(business_router, prefix="/api")
    app.include_router(lakebase_router, prefix="/api")

    @app.get("/health/lakebase", tags=["health"])
    def lakebase_health():
        from app.providers.databricks.lakebase import healthcheck

        return healthcheck()

    @app.get("/favicon.ico", include_in_schema=False, response_model=None)
    def favicon():
        from pathlib import Path

        ico_asset = Path(__file__).resolve().parent / "assets" / "sentrixdq-favicon.ico"
        if ico_asset.exists():
            return FileResponse(
                ico_asset,
                media_type="image/x-icon",
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )
        svg_path = frontend_dist / "sentrixdq-logo.svg"
        if svg_path.exists():
            return FileResponse(
                svg_path,
                media_type="image/svg+xml",
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )
        return JSONResponse(status_code=404, content={"error": {"message": "Favicon not found."}})

    @app.get("/{full_path:path}", response_model=None)
    def frontend_spa_fallback(full_path: str, request: Request) -> FileResponse | JSONResponse:
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": {"message": "API endpoint not found."}})
        if frontend_index.exists():
            requested = frontend_dist / full_path
            if requested.exists() and requested.is_file():
                resp = FileResponse(requested)
                if full_path.startswith("assets/"):
                    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return resp
            accept = request.headers.get("accept", "")
            if "text/html" in accept or "*/*" in accept:
                return FileResponse(frontend_index)
        return JSONResponse(status_code=404, content={"error": {"message": "Not found."}})

    @app.on_event("startup")
    async def startup_event():
        import asyncio
        import logging

        logger = logging.getLogger(__name__)

        async def _background_seed():
            try:
                from app.core.container import get_user_repository

                await asyncio.to_thread(get_user_repository().seed_admin)
                logger.info("Admin seeding completed in background.")
            except Exception as e:
                logger.warning("Admin seeding background task failed: %s", e)

        asyncio.create_task(_background_seed())

        try:
            from anyio import to_thread

            to_thread.current_default_thread_pool_size = 100
            logger.info("Increased default thread pool size to 100.")
        except Exception as e:
            logger.warning("Failed to increase thread pool size: %s", e)

        if settings.enable_background_scheduler:
            from app.services.platform.native_mode import use_apscheduler

            if use_apscheduler():
                try:
                    from app.services.scheduler.table_scheduler import start_scheduler

                    await asyncio.to_thread(start_scheduler)
                    logger.info("Background table scheduler started and schedules loaded from store.")
                except Exception as e:
                    logger.warning("Failed to start background scheduler: %s", e)
            else:
                logger.info(
                    "APScheduler disabled — production scheduling uses Databricks Workflows + /api/scheduler/workflows/tick."
                )
        else:
            logger.info("Background scheduler disabled (ENABLE_BACKGROUND_SCHEDULER=false).")

        if settings.platform == "databricks":
            from app.services.databricks.workspace_identity import is_workspace_identity_active

            if is_workspace_identity_active():
                try:
                    from app.services.databricks.workspace_connection_service import ensure_workspace_connection

                    await asyncio.to_thread(ensure_workspace_connection)
                    logger.info("[databricks] Workspace-native connection bound.")
                except Exception as e:
                    logger.warning("[databricks] Workspace connection bind failed: %s", e)
            logger.info(
                "[databricks] Backend mode enabled. Unity Catalog objects are provisioned per saved connection."
            )

        try:
            from app.services.cache.metadata.warmup import start_metadata_cache_warmup

            start_metadata_cache_warmup()
        except Exception as e:
            logger.warning("Metadata cache warmup failed to start: %s", e)

        import os

        if os.getenv("LAKEBASE_INIT_SCHEMA", "false").lower() == "true":
            from app.providers.databricks.lakebase import init_schema

            logger.info("[lakebase] Starting schema initialization...")
            await asyncio.to_thread(init_schema)
            logger.info("[lakebase] Schema initialization completed.")

    @app.on_event("shutdown")
    async def shutdown_event():
        import logging

        logger = logging.getLogger(__name__)
        logger.info("Shutting down DQ Demo backend...")
        try:
            from app.services.scheduler.table_scheduler import stop_scheduler

            stop_scheduler()
        except Exception as e:
            logger.warning("Failed to stop background scheduler: %s", e)
        try:
            shutdown_opentelemetry()
        except Exception:
            pass
        try:
            from app.providers.databricks.lakebase import close_all_pools

            close_all_pools()
            logger.info("[lakebase] Connection pools closed.")
        except Exception as e:
            logger.warning("[lakebase] Pool cleanup skipped: %s", e)

    return app


app = create_app()
