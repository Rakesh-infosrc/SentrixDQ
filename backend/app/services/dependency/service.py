from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from app.services.dependency.config import normalize_dependency_config
from app.services.dependency.registry import get_dependency_checker
from app.services.dependency.types import DependencyCheckResult

logger = logging.getLogger(__name__)


def _load_connection_credentials(datasource: str, connection_id: str | None) -> dict[str, Any] | None:
    if not connection_id:
        return None
    try:
        from app.services.platform.store_factory import get_secret_store

        return get_secret_store().load_secret(datasource, connection_id)
    except Exception as e:
        logger.warning("Failed to load credentials for dependency check: %s", e)
        return None


def _dependency_credential_overrides(dependency_extras: dict[str, Any] | None) -> dict[str, Any]:
    """Per-schedule fields merged onto warehouse connection creds (e.g. Composer Airflow URI)."""
    if not dependency_extras:
        return {}
    overrides: dict[str, Any] = {}
    uri = str(
        dependency_extras.get("composer_airflow_uri") or dependency_extras.get("airflow_uri") or ""
    ).strip().rstrip("/")
    if uri:
        overrides["composer_airflow_uri"] = uri
    for key in ("dataflow_region", "cloud_run_location"):
        val = str(dependency_extras.get(key) or "").strip()
        if val:
            overrides[key] = val
    return overrides


def _credentials_for_dependency_check(
    table_datasource: str,
    connection_id: str | None,
    dependency_extras: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    base = _load_connection_credentials(table_datasource, connection_id) or {}
    merged = {**base, **_dependency_credential_overrides(dependency_extras)}
    if not merged:
        return None
    return merged


def validate_dependency(
    *,
    table_datasource: str,
    dependency_provider: str,
    dependency_type: str,
    dependency_identifier: str,
    connection_id: str | None,
    dependency_extras: dict[str, Any] | None = None,
) -> DependencyCheckResult:
    """Validate a single identifier (no bulk listing)."""
    checker = get_dependency_checker(dependency_provider, dependency_type)
    if not checker:
        return DependencyCheckResult(
            exists=False,
            message=(
                f"Unsupported dependency type '{dependency_type}' "
                f"for provider '{dependency_provider}'."
            ),
        )

    creds = _credentials_for_dependency_check(
        table_datasource, connection_id, dependency_extras
    )
    if not creds:
        return DependencyCheckResult(
            exists=False,
            message="Missing warehouse credentials for this connection.",
        )

    return checker.validate(creds, dependency_identifier)


@dataclass
class SchedulerDependencyEvaluation:
    satisfied: bool
    reason: str
    check: DependencyCheckResult | None
    normalized_config: dict[str, Any] | None
    dependency_metadata: dict[str, Any] | None = None


def _dependency_metadata_from_check(
    norm: dict[str, Any],
    check: DependencyCheckResult,
) -> dict[str, Any]:
    return {
        "dependency_provider": norm.get("dependency_provider"),
        "dependency_type": norm.get("dependency_type"),
        "dependency_identifier": norm.get("dependency_identifier"),
        "validation_window_hours": norm.get("validation_window_hours"),
        "dependency_name": check.name,
        "dependency_status": check.last_run_status,
        "dependency_last_run": check.last_run_time,
    }


def evaluate_dependency_for_scheduler(
    *,
    table_datasource: str,
    dependency_config: dict[str, Any] | None,
    connection_id: str | None,
) -> SchedulerDependencyEvaluation:
    """
    Returns satisfied=True when job gating is off or dependency conditions pass.
    """
    norm = normalize_dependency_config(
        dependency_config,
        table_datasource=table_datasource,
    )
    if not norm:
        return SchedulerDependencyEvaluation(
            satisfied=True,
            reason="",
            check=None,
            normalized_config=None,
        )

    provider = norm["dependency_provider"]
    dep_type = norm["dependency_type"]
    identifier = norm["dependency_identifier"]
    window_h = int(norm["validation_window_hours"])

    check = validate_dependency(
        table_datasource=table_datasource,
        dependency_provider=provider,
        dependency_type=dep_type,
        dependency_identifier=identifier,
        connection_id=connection_id,
        dependency_extras=norm,
    )
    meta_base = {
        "dependency_provider": provider,
        "dependency_type": dep_type,
        "dependency_identifier": identifier,
        "validation_window_hours": window_h,
    }

    if not check.exists:
        msg = check.message or f"Dependency '{identifier}' was not found."
        return SchedulerDependencyEvaluation(
            satisfied=False,
            reason=f"Skipped because of job dependency. {msg}",
            check=check,
            normalized_config=norm,
            dependency_metadata={**meta_base, "dependency_status": "NOT_FOUND"},
        )

    meta = _dependency_metadata_from_check(norm, check)
    status = (check.last_run_status or "UNKNOWN").upper()
    if status != "SUCCESS":
        body = (
            f"{provider}/{dep_type} '{identifier}' latest status is {status} "
            f"(SUCCESS is required)."
        )
        return SchedulerDependencyEvaluation(
            satisfied=False,
            reason=f"Skipped because of job dependency. {body}",
            check=check,
            normalized_config=norm,
            dependency_metadata=meta,
        )

    ref_ms = check.last_run_time_ms
    if ref_ms:
        hours_ago = (int(time.time() * 1000) - ref_ms) / (1000 * 60 * 60)
        if hours_ago > window_h:
            body = (
                f"{provider}/{dep_type} '{identifier}' last successful completion was "
                f"{hours_ago:.1f} hours ago (a success within the last {window_h} hours is required)."
            )
            return SchedulerDependencyEvaluation(
                satisfied=False,
                reason=f"Skipped because of job dependency. {body}",
                check=check,
                normalized_config=norm,
                dependency_metadata=meta,
            )
        logger.info(
            "Dependency satisfied: %s/%s %s succeeded %.1f hours ago (window %sh).",
            provider,
            dep_type,
            identifier,
            hours_ago,
            window_h,
        )
    else:
        logger.warning(
            "Dependency %s/%s %s reported SUCCESS but no completion timestamp; allowing run.",
            provider,
            dep_type,
            identifier,
        )

    return SchedulerDependencyEvaluation(
        satisfied=True,
        reason="",
        check=check,
        normalized_config=norm,
        dependency_metadata=meta,
    )
