"""Databricks Workflow integration helpers."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import requests

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.delta_store import DatabricksDeltaStore

logger = logging.getLogger(__name__)


class DatabricksWorkflowProvider:
    def __init__(self) -> None:
        self._settings = get_databricks_settings()
        self._runs = DatabricksDeltaStore("scheduler", "job_runs", key_column="job_run_id")

    def _headers(self) -> dict[str, str]:
        token = self._settings.access_token
        if not token:
            try:
                from app.services.databricks.workspace_identity import (
                    get_service_principal_token,
                    is_workspace_identity_active,
                )

                if is_workspace_identity_active():
                    token = get_service_principal_token()
            except Exception:
                token = None
        if not token:
            raise RuntimeError("Databricks access token is required for workflow runs.")
        return {"Authorization": f"Bearer {token}"}

    def _base_url(self) -> str:
        host = self._settings.host
        if not host:
            from app.services.databricks.workspace_identity import workspace_host

            host = workspace_host()
        if not host:
            raise RuntimeError("DATABRICKS_HOST is required for Databricks workflow runs.")
        hostname = str(host).removeprefix("https://").removeprefix("http://").strip("/")
        return f"https://{hostname}"

    def run_job_now(self, job_id: int, parameters: dict[str, Any] | None = None) -> str | None:
        resp = requests.post(
            f"{self._base_url()}/api/2.1/jobs/run-now",
            headers=self._headers(),
            json={"job_id": int(job_id), "notebook_params": parameters or {}},
            timeout=self._settings.request_timeout_seconds,
        )
        if resp.status_code >= 400:
            logger.warning("[databricks-workflow] run-now failed: %s", resp.text[:300])
            return None
        run_id = str(resp.json().get("run_id") or "")
        return run_id or None

    def record_job_run(
        self,
        *,
        schedule_id: str | None,
        connection_id: str | None,
        status: str,
        payload: dict[str, Any] | None = None,
    ) -> str:
        job_run_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        doc = {
            "job_run_id": job_run_id,
            "schedule_id": schedule_id,
            "connection_id": connection_id,
            "status": status,
            "started_at": now,
            "completed_at": None,
            "payload": payload or {},
        }
        self._runs.upsert(
            job_run_id,
            doc,
            typed_values={
                "job_run_id": job_run_id,
                "schedule_id": schedule_id,
                "connection_id": connection_id,
                "status": status,
                "started_at": now,
                "completed_at": None,
            },
        )
        return job_run_id
