"""Databricks scheduler adapter."""

from __future__ import annotations

import logging
from typing import Any

from app.providers.databricks.workflow_adapter import DatabricksWorkflowProvider

logger = logging.getLogger(__name__)


class DatabricksSchedulerAdapter:
    """Publish scheduled DQ work into the Delta-backed queue.

    A shared Databricks Workflow should poll ``scheduler.queue`` and execute
    due work without creating one workflow per rule.
    """

    def __init__(self) -> None:
        self.workflow = DatabricksWorkflowProvider()

    def publish_table_run_event(self, payload: dict[str, Any]) -> str | None:
        try:
            from app.core.container import get_platform_container

            return get_platform_container().queue.publish(
                "scheduler",
                payload,
                attributes={
                    "datasource": str(payload.get("datasource", "")),
                    "table_name": str(payload.get("table_name", "")),
                    "env": str(payload.get("env", "")),
                },
            )
        except Exception as exc:
            logger.warning("[databricks-scheduler] publish failed: %s", exc)
            return None

    def ensure_shared_workflow(self, *, job_id: int | None = None) -> str | None:
        """Trigger or record the shared orchestrator workflow when configured."""

        if job_id is None:
            return self.workflow.record_job_run(
                schedule_id=None,
                connection_id=None,
                status="REGISTERED",
                payload={"mode": "shared-orchestrator"},
            )
        return self.workflow.run_job_now(job_id, {"mode": "shared-orchestrator"})
