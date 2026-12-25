from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

import requests

from app.services.dependency.base import DependencyChecker
from app.services.dependency.types import DependencyCheckResult
from app.services.databricks_job_service import _normalize_hostname, get_latest_job_status

logger = logging.getLogger(__name__)


def _iso_from_ms(ms: int | None) -> str | None:
    if not ms:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()
    except Exception:
        return None


class DatabricksJobChecker(DependencyChecker):
    def validate(self, creds: dict[str, Any], identifier: str) -> DependencyCheckResult:
        job_id = str(identifier).strip()
        if not job_id:
            return DependencyCheckResult(exists=False, message="Identifier is required.")

        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        if not host or not token:
            return DependencyCheckResult(exists=False, message="Missing Databricks credentials.")

        base_url = _normalize_hostname(str(host))
        headers = {"Authorization": f"Bearer {token}"}

        try:
            r = requests.get(
                f"{base_url}/api/2.1/jobs/get",
                headers=headers,
                params={"job_id": job_id},
                timeout=15,
            )
            if r.status_code != 200:
                return DependencyCheckResult(
                    exists=False,
                    message=f"Databricks job {job_id} was not found.",
                )
            name = (r.json().get("settings") or {}).get("name") or f"Job {job_id}"
        except Exception as e:
            logger.warning("Databricks job get failed: %s", e)
            return DependencyCheckResult(exists=False, message="Could not reach Databricks Jobs API.")

        status, ref_ms = get_latest_job_status(creds, job_id)
        return DependencyCheckResult(
            exists=True,
            name=name,
            last_run_status=status,
            last_run_time=_iso_from_ms(ref_ms),
            last_run_time_ms=ref_ms,
        )


class DatabricksPipelineChecker(DependencyChecker):
    def validate(self, creds: dict[str, Any], identifier: str) -> DependencyCheckResult:
        pipeline_id = str(identifier).strip()
        if not pipeline_id:
            return DependencyCheckResult(exists=False, message="Identifier is required.")

        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        if not host or not token:
            return DependencyCheckResult(exists=False, message="Missing Databricks credentials.")

        base_url = _normalize_hostname(str(host))
        headers = {"Authorization": f"Bearer {token}"}

        try:
            r = requests.get(
                f"{base_url}/api/2.0/pipelines/{pipeline_id}",
                headers=headers,
                timeout=15,
            )
            if r.status_code != 200:
                return DependencyCheckResult(
                    exists=False,
                    message=f"Databricks pipeline {pipeline_id} was not found.",
                )
            data = r.json()
            name = (data.get("spec") or {}).get("name") or f"Pipeline {pipeline_id}"
        except Exception as e:
            logger.warning("Databricks pipeline get failed: %s", e)
            return DependencyCheckResult(exists=False, message="Could not reach Databricks Pipelines API.")

        status, ref_ms = _latest_pipeline_update(base_url, headers, pipeline_id)
        return DependencyCheckResult(
            exists=True,
            name=name,
            last_run_status=status,
            last_run_time=_iso_from_ms(ref_ms),
            last_run_time_ms=ref_ms,
        )


def _latest_pipeline_update(
    base_url: str, headers: dict[str, str], pipeline_id: str
) -> tuple[str, Optional[int]]:
    """Best-effort latest pipeline update state."""
    try:
        r = requests.get(
            f"{base_url}/api/2.0/pipelines/{pipeline_id}/updates",
            headers=headers,
            params={"max_results": 1},
            timeout=15,
        )
        if r.status_code != 200:
            return "UNKNOWN", None
        updates = r.json().get("updates") or []
        if not updates:
            return "NOT RUN", None
        latest = updates[0]
        state = str(latest.get("state") or latest.get("update_id") or "UNKNOWN")
        ref_ms = latest.get("creation_time") or latest.get("start_time")
        normalized = "SUCCESS" if state.upper() in ("COMPLETED", "SUCCESS") else (
            "FAILED" if state.upper() in ("FAILED", "CANCELED") else state
        )
        return normalized, int(ref_ms) if ref_ms else None
    except Exception as e:
        logger.warning("Pipeline updates list failed: %s", e)
        return "UNKNOWN", None
