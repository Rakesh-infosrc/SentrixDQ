from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from app.domain.auth_models import AuditLog, User
from app.core.container import get_user_repository

logger = logging.getLogger(__name__)

_AUDIT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="audit-log")


def _persist_audit_log(log: AuditLog) -> None:
    try:
        get_user_repository().log_activity(log)
    except Exception as exc:
        logger.warning("Async audit log write failed: %s", exc)


class AuditService:
    @staticmethod
    def log_action(
        user: User,
        action: str,
        object_type: str,
        object_id: str,
        details: str | Dict[str, Any],
    ):
        """
        Record a security-sensitive action to the audit log without blocking the request path.
        Actions: "CREATED", "UPDATED", "DELETED", "RUN", "LOGIN", "ACCESS_DENIED"
        """
        if isinstance(details, dict):
            details_str = json.dumps(details)
        else:
            details_str = str(details)

        log = AuditLog(
            username=user.username,
            action=action,
            object_type=object_type,
            object_id=object_id,
            details=details_str,
            timestamp=datetime.now(timezone.utc),
        )

        logger.info(f"[AUDIT] {user.username} | {action} | {object_type}:{object_id} | {details_str}")
        try:
            _AUDIT_EXECUTOR.submit(_persist_audit_log, log)
        except Exception as exc:
            logger.error(f"Failed to enqueue audit log: {exc}")

    @staticmethod
    def log_activity(
        user: User,
        action: str,
        resource_type: str,
        resource_id: str,
        details: str | Dict[str, Any],
    ):
        AuditService.log_action(user, action, resource_type, resource_id, details)

    @staticmethod
    def log_config_change(
        user: User,
        action: str,
        resource_type: str,
        resource_id: str,
        details: str | Dict[str, Any],
    ):
        AuditService.log_action(user, action, resource_type, resource_id, details)

    @staticmethod
    def log_access_denied(user: User, resource_type: str, resource_id: str):
        AuditService.log_action(
            user=user,
            action="ACCESS_DENIED",
            object_type=resource_type,
            object_id=resource_id,
            details=f"User {user.username} attempted unauthorized access.",
        )


audit_service = AuditService()
