from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.dependency.base import DependencyChecker
from app.services.dependency.types import DependencyCheckResult
from app.services.pipeline_status_service import _get_snowflake_task_status


class SnowflakeTaskChecker(DependencyChecker):
    def validate(self, creds: dict[str, Any], identifier: str) -> DependencyCheckResult:
        task = str(identifier).strip()
        if not task:
            return DependencyCheckResult(exists=False, message="Identifier is required.")
        status, ref_ms = _get_snowflake_task_status(creds, task)
        if status == "NOT RUN":
            return DependencyCheckResult(
                exists=False,
                message=f"Snowflake task '{task}' was not found or has no history.",
            )
        last_iso = None
        if ref_ms:
            last_iso = datetime.fromtimestamp(ref_ms / 1000, tz=timezone.utc).isoformat()
        return DependencyCheckResult(
            exists=True,
            name=task,
            last_run_status=status,
            last_run_time=last_iso,
            last_run_time_ms=ref_ms,
        )
