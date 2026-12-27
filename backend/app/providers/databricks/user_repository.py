"""Databricks user/session/audit repository."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

from app.core.config import get_settings
from app.domain.auth_models import AuditLog, SessionRecord, User, UserRole
from app.providers.databricks.delta_store import DatabricksDeltaStore
from app.services.auth_service import AuthService


def _model_doc(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json") if hasattr(model, "model_dump") else dict(model)


class DatabricksUserRepository:
    def __init__(self) -> None:
        self._users = DatabricksDeltaStore("control", "users", key_column="user_id")
        self._scopes = DatabricksDeltaStore("control", "user_scopes", key_column="user_id")
        self._sessions = DatabricksDeltaStore("control", "sessions", key_column="session_id")
        self._audit = DatabricksDeltaStore("audit", "audit_logs", key_column="audit_id")

    def seed_admin(self) -> None:
        settings = get_settings()
        if self.get_user_by_username(settings.default_admin_username):
            return
        user = User(
            user_id="admin",
            username=settings.default_admin_username,
            email="admin@example.com",
            password_hash=AuthService.hash_password(settings.default_admin_password),
            name="Default Admin",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
            org_id="root",
            allowed_datasources=["*"],
            allowed_connections=["*"],
            allowed_tables=["*"],
            allowed_dashboards=["*"],
        )
        self.create_user(
            user,
            ["*"],
            allowed_connections=["*"],
            allowed_tables=["*"],
            allowed_dashboards=["*"],
        )

    def get_user_by_username(self, username: str) -> User | None:
        for doc in self._users.list():
            if doc.get("username") == username:
                return User(**{**doc, **self.get_user_scope_full(doc.get("user_id"))})
        return None

    def get_member_preview(self, user_id: str) -> dict[str, Any] | None:
        doc = self._users.get(user_id)
        if not doc:
            return None
        return {
            "user_id": doc.get("user_id"),
            "username": doc.get("username"),
            "name": doc.get("name"),
            "email": doc.get("email"),
            "role": doc.get("role"),
        }

    def get_user_raw_by_id(self, user_id: str) -> tuple[bool, dict[str, Any] | None]:
        doc = self._users.get(user_id)
        return (doc is not None, doc)

    def create_user(
        self,
        user: User,
        allowed_datasources: list[str],
        allowed_connections: list[str] | None = None,
        allowed_tables: list[str] | None = None,
        allowed_dashboards: list[str] | None = None,
    ) -> None:
        doc = _model_doc(user)
        self._users.upsert(
            user.user_id,
            doc,
            typed_values={
                "user_id": user.user_id,
                "username": user.username,
                "email": user.email,
                "role": user.role.value if hasattr(user.role, "value") else str(user.role),
                "is_active": user.is_active,
                "org_id": user.org_id,
                "managed_by": user.managed_by,
                "created_by": user.created_by or user.managed_by,
                "created_at": user.created_at,
                "last_login": user.last_login,
            },
        )
        self.update_user_scope(
            user.user_id,
            allowed_datasources=allowed_datasources,
            allowed_connections=allowed_connections or [],
            allowed_tables=allowed_tables or [],
            allowed_dashboards=allowed_dashboards or [],
        )

    def list_users(
        self,
        org_id: str | None = None,
        managed_by: str | None = None,
        caller_role: str | None = None,
    ) -> list[User]:
        users: list[User] = []
        for doc in self._users.list():
            if org_id and doc.get("org_id") != org_id:
                continue
            if managed_by and doc.get("managed_by") != managed_by and doc.get("created_by") != managed_by:
                continue
            users.append(User(**{**doc, **self.get_user_scope_full(doc.get("user_id"))}))
        return users

    def get_usernames_in_org(self, org_id: str) -> list[str]:
        return [u.username for u in self.list_users(org_id=org_id)]

    def get_usernames_supervised_by(self, org_id: str | None, admin_username: str) -> list[str]:
        return [
            u.username
            for u in self.list_users(org_id=org_id)
            if u.managed_by == admin_username or u.created_by == admin_username
        ]

    def get_user_scope(self, user_id: str) -> list[str]:
        return list(self.get_user_scope_full(user_id).get("allowed_datasources", []))

    def get_user_scope_full(self, user_id: str) -> dict[str, Any]:
        doc = self._scopes.get(user_id) or {}
        return {
            "allowed_datasources": doc.get("allowed_datasources", []),
            "allowed_connections": doc.get("allowed_connections", []),
            "allowed_tables": doc.get("allowed_tables", []),
            "allowed_dashboards": doc.get("allowed_dashboards", []),
        }

    def update_user_scope(
        self,
        user_id: str,
        allowed_datasources: list[str] | None = None,
        allowed_connections: list[str] | None = None,
        allowed_tables: list[str] | None = None,
        allowed_dashboards: list[str] | None = None,
    ) -> None:
        existing = self._scopes.get(user_id) or {"user_id": user_id}
        if allowed_datasources is not None:
            existing["allowed_datasources"] = allowed_datasources
        if allowed_connections is not None:
            existing["allowed_connections"] = allowed_connections
        if allowed_tables is not None:
            existing["allowed_tables"] = allowed_tables
        if allowed_dashboards is not None:
            existing["allowed_dashboards"] = allowed_dashboards
        existing["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._scopes.upsert(
            user_id,
            existing,
            typed_values={
                "user_id": user_id,
                "allowed_datasources": existing.get("allowed_datasources", []),
                "allowed_connections": existing.get("allowed_connections", []),
                "allowed_tables": existing.get("allowed_tables", []),
                "allowed_dashboards": existing.get("allowed_dashboards", []),
                "org_id": existing.get("org_id"),
                "updated_at": existing.get("updated_at"),
            },
        )

    def update_user(self, user_id: str, updates: dict[str, Any]) -> None:
        doc = self._users.get(user_id)
        if not doc:
            return
        clean_updates = dict(updates)
        password = clean_updates.pop("password", None)
        if password:
            clean_updates["password_hash"] = AuthService.hash_password(str(password))
        doc.update(clean_updates)
        scope = self.get_user_scope_full(user_id)
        merged_ds = clean_updates.get("allowed_datasources", scope.get("allowed_datasources", []))
        merged_conn = clean_updates.get("allowed_connections", scope.get("allowed_connections", []))
        merged_tbl = clean_updates.get("allowed_tables", scope.get("allowed_tables", []))
        merged_dash = clean_updates.get("allowed_dashboards", scope.get("allowed_dashboards", []))
        self.create_user(
            User(**{**doc, "allowed_datasources": merged_ds, "allowed_connections": merged_conn, "allowed_tables": merged_tbl, "allowed_dashboards": merged_dash}),
            list(merged_ds),
            allowed_connections=list(merged_conn),
            allowed_tables=list(merged_tbl),
            allowed_dashboards=list(merged_dash),
        )

    def add_assigned_application(self, user_id: str, app_id: str) -> None:
        self._mutate_list(user_id, "assigned_application_ids", app_id, add=True)

    def remove_assigned_application(self, user_id: str, app_id: str) -> None:
        self._mutate_list(user_id, "assigned_application_ids", app_id, add=False)

    def delete_user(self, user_id: str) -> None:
        self._users.delete(user_id)
        self._scopes.delete(user_id)

    def log_activity(self, log: AuditLog) -> None:
        audit_id = str(uuid4())
        doc = _model_doc(log)
        try:
            self._audit.upsert(
                audit_id,
                doc,
                typed_values={
                    "audit_id": audit_id,
                    "username": log.username,
                    "action": log.action,
                    "object_type": log.object_type,
                    "object_id": log.object_id,
                    "event_timestamp": log.timestamp,
                    "event_date": log.timestamp.date().isoformat(),
                    "details": log.details,
                },
            )
        except Exception as exc:
            # Audit persistence uses the platform bootstrap catalog; do not block API calls
            # when global DATABRICKS_* env vars are unset (connection-scoped credentials only).
            logger.warning("[databricks-users] audit log write skipped: %s", exc)

    def list_audit_logs(
        self,
        *,
        limit: int = 100,
        username: str | None = None,
        action: str | None = None,
        object_type: str | None = None,
    ) -> list[dict[str, Any]]:
        try:
            docs = self._audit.list()
        except Exception as exc:
            logger.warning("[databricks-users] audit log read failed: %s", exc)
            return []
        out: list[dict[str, Any]] = []
        for doc in docs:
            if username and str(doc.get("username") or "").casefold() != username.casefold():
                continue
            if action and str(doc.get("action") or "").upper() != action.upper():
                continue
            if object_type and str(doc.get("object_type") or "").upper() != object_type.upper():
                continue
            out.append(doc)
        out.sort(key=lambda d: str(d.get("timestamp") or d.get("event_timestamp") or ""), reverse=True)
        return out[:limit]

    def create_session(self, session: SessionRecord) -> None:
        doc = _model_doc(session)
        self._sessions.upsert(
            session.session_id,
            doc,
            typed_values={
                "session_id": session.session_id,
                "user_id": session.user_id,
                "username": session.username,
                "last_activity": session.last_activity,
                "expires_at": session.expires_at,
                "created_at": session.created_at,
                "client_ip": session.client_ip,
                "user_agent": session.user_agent,
            },
        )

    def get_session(self, session_id: str) -> SessionRecord | None:
        doc = self._sessions.get(session_id)
        return SessionRecord(**doc) if doc else None

    def update_session_activity(self, session_id: str, minutes: int = 60) -> None:
        doc = self._sessions.get(session_id)
        if not doc:
            return
        now = datetime.utcnow()
        doc["last_activity"] = now
        doc["expires_at"] = now + timedelta(minutes=minutes)
        self.create_session(SessionRecord(**doc))

    def delete_session(self, session_id: str) -> None:
        self._sessions.delete(session_id)

    def add_user_to_team(self, user_id: str, team_id: str) -> None:
        self._mutate_list(user_id, "team_ids", team_id, add=True)

    def remove_user_from_team(self, user_id: str, team_id: str) -> None:
        self._mutate_list(user_id, "team_ids", team_id, add=False)

    def _mutate_list(self, user_id: str, field: str, value: str, *, add: bool) -> None:
        doc = self._users.get(user_id)
        if not doc:
            return
        values = list(doc.get(field) or [])
        if add and value not in values:
            values.append(value)
        if not add:
            values = [v for v in values if v != value]
        doc[field] = values
        self.create_user(User(**{**doc, **self.get_user_scope_full(user_id)}), self.get_user_scope(user_id))
