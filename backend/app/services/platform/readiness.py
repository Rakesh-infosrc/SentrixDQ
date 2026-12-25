"""Application readiness checks for Databricks App deployment."""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.databricks_config import get_databricks_settings

logger = logging.getLogger(__name__)


def _check_status(name: str, ok: bool, *, detail: str | None = None, skipped: bool = False) -> dict[str, Any]:
    if skipped:
        return {"name": name, "status": "skipped", "detail": detail}
    if ok:
        return {"name": name, "status": "ok", "detail": detail}
    return {"name": name, "status": "failed", "detail": detail}


def _warehouse_client():
    """Resolve SQL client from workspace identity, then env fallbacks."""
    from app.providers.databricks.sql_client import DatabricksSqlClient
    from app.services.databricks.workspace_identity import is_workspace_identity_active

    if is_workspace_identity_active():
        try:
            client = DatabricksSqlClient()
            client.validate_configured()
            return client
        except Exception as exc:
            logger.debug("[readiness] workspace identity client: %s", exc)

    dbx = get_databricks_settings()
    host = (dbx.host or "").strip()
    http_path = (dbx.http_path or "").strip()
    token = (dbx.access_token or "").strip()
    if host and http_path and token:
        return DatabricksSqlClient(
            server_hostname=host,
            http_path=http_path,
            access_token=token,
        )
    return None


def check_readiness() -> dict[str, Any]:
    settings = get_settings()
    checks: list[dict[str, Any]] = []

    checks.append(_check_status("application", True, detail="FastAPI process is running"))

    platform = (settings.platform or "databricks").lower()
    if platform != "databricks":
        return {
            "status": "ready",
            "platform": platform,
            "checks": checks,
        }

    from app.services.databricks.workspace_identity import is_workspace_identity_active

    checks.append(
        _check_status(
            "workspace_identity",
            is_workspace_identity_active(),
            detail="active" if is_workspace_identity_active() else "disabled",
        )
    )

    dbx = get_databricks_settings()
    checks.append(_check_delta_connectivity(dbx))
    checks.append(_check_sql_warehouse_connectivity(dbx))
    checks.append(_check_scheduler_config(settings))

    failed = [c for c in checks if c["status"] == "failed"]
    status = "not_ready" if failed else "ready"

    return {
        "status": status,
        "platform": platform,
        "checks": checks,
    }


def _check_scheduler_config(settings: Any) -> dict[str, Any]:
    from app.services.platform.native_mode import use_workflow_scheduler

    if not use_workflow_scheduler():
        return _check_status("scheduler", True, skipped=True, detail="APScheduler mode")
    token = (settings.scheduler_secret_token or "").strip()
    if not token:
        return _check_status(
            "scheduler",
            True,
            skipped=True,
            detail="SCHEDULER_SECRET_TOKEN not set; configure before enabling workflow tick",
        )
    return _check_status("scheduler", True, detail="workflow scheduler configured")


def _check_delta_connectivity(dbx: Any) -> dict[str, Any]:
    catalog = (dbx.default_catalog or "").strip()
    if not catalog:
        return _check_status(
            "delta",
            True,
            skipped=True,
            detail="DATABRICKS_DQ_CATALOG not configured; skipped until connection provisioning",
        )

    client = _warehouse_client()
    if client is None:
        return _check_status(
            "delta",
            True,
            skipped=True,
            detail="Warehouse credentials not available yet; skipped until workspace binding",
        )

    try:
        from app.providers.databricks.sql_client import quote_identifier

        client.fetch_one(f"SELECT 1 AS ok FROM {quote_identifier(catalog)}.information_schema.tables LIMIT 1")
        return _check_status("delta", True, detail=f"catalog={catalog}")
    except Exception as exc:
        message = str(exc)
        if "credentials are incomplete" in message.lower() or "not configured" in message.lower():
            return _check_status(
                "delta",
                True,
                skipped=True,
                detail="Warehouse credentials not available yet; skipped until workspace binding",
            )
        logger.warning("[readiness] Delta connectivity check failed: %s", exc)
        return _check_status("delta", False, detail=message)


def _check_sql_warehouse_connectivity(dbx: Any) -> dict[str, Any]:
    client = _warehouse_client()
    if client is None:
        return _check_status(
            "sql_warehouse",
            True,
            skipped=True,
            detail="Warehouse credentials not bound; skipped until Apps sql-warehouse resource",
        )
    try:
        client.fetch_one("SELECT 1 AS ok")
        host = getattr(client, "server_hostname", None) or dbx.host
        return _check_status("sql_warehouse", True, detail=f"host={host}")
    except Exception as exc:
        logger.warning("[readiness] SQL Warehouse connectivity check failed: %s", exc)
        return _check_status("sql_warehouse", False, detail=str(exc))
