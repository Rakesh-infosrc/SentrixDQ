import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.domain.auth_models import AuditLog, User
from app.core.container import get_user_repository

logger = logging.getLogger(__name__)

class AuditService:
    @staticmethod
    def log_action(
        user: User,
        action: str,
        object_type: str,
        object_id: str,
        details: str | Dict[str, Any]
    ):
        """
        Record a security-sensitive action to the audit log.
        Actions: "CREATED", "UPDATED", "DELETED", "RUN", "LOGIN", "ACCESS_DENIED"
        """
        if isinstance(details, dict):
            import json
            details_str = json.dumps(details)
        else:
            details_str = str(details)

        log = AuditLog(
            username=user.username,
            action=action,
            object_type=object_type,
            object_id=object_id,
            details=details_str,
            timestamp=datetime.now(timezone.utc)
        )
        
        try:
            get_user_repository().log_activity(log)
            # Also log to standard output for log aggregators (Cloud Logging / Datadog)
            logger.info(f"[AUDIT] {user.username} | {action} | {object_type}:{object_id} | {details_str}")
        except Exception as e:
            logger.error(f"Failed to write audit log: {e}")

    @staticmethod
    def log_activity(
        user: User,
        action: str,
        resource_type: str,
        resource_id: str,
        details: str | Dict[str, Any]
    ):
        AuditService.log_action(user, action, resource_type, resource_id, details)

    @staticmethod
    def log_config_change(
        user: User,
        action: str,
        resource_type: str,
        resource_id: str,
        details: str | Dict[str, Any]
    ):
        # We can add extra logic here later for config versioning/tracking
        AuditService.log_action(user, action, resource_type, resource_id, details)

    @staticmethod
    def log_access_denied(user: User, resource_type: str, resource_id: str):
        AuditService.log_action(
            user=user,
            action="ACCESS_DENIED",
            object_type=resource_type,
            object_id=resource_id,
            details=f"User {user.username} attempted unauthorized access."
        )

audit_service = AuditService()
