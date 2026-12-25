"""Databricks native platform mode flags (Phase 3)."""

from __future__ import annotations

from app.core.config import Environment, get_settings
from app.providers.databricks.control_plane_store import json_bootstrap_enabled


def delta_only_mode() -> bool:
    """Unity Catalog Delta is authoritative; JSON bootstrap mirrors are disabled."""
    import os

    return os.getenv("DATABRICKS_JSON_BOOTSTRAP", "true").lower() in {"0", "false", "no"}


def local_secrets_allowed() -> bool:
    """Local encrypted credential files are permitted (dev only)."""
    settings = get_settings()
    if (settings.platform or "").lower() == "databricks" and settings.environment in (
        Environment.PROD,
        Environment.STAGING,
    ):
        return False
    return bool(settings.use_local_secrets)


def use_apscheduler() -> bool:
    """In-process APScheduler — local development only on Databricks platform."""
    settings = get_settings()
    if not settings.enable_background_scheduler:
        return False
    if (settings.platform or "").lower() == "databricks" and settings.environment in (
        Environment.PROD,
        Environment.STAGING,
    ):
        return False
    return True


def use_workflow_scheduler() -> bool:
    """Production Databricks scheduling via Workflows + Delta queue."""
    settings = get_settings()
    return (settings.platform or "").lower() == "databricks" and not use_apscheduler()


def is_native_production() -> bool:
    settings = get_settings()
    return (
        (settings.platform or "").lower() == "databricks"
        and settings.environment in (Environment.PROD, Environment.STAGING)
        and delta_only_mode()
        and not local_secrets_allowed()
    )
