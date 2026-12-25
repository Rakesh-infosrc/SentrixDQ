"""
User and session repository contract.

Wraps auth/RBAC persistence without exposing Firestore types.
"""

from __future__ import annotations

from typing import Any, Protocol

from app.domain.auth_models import AuditLog, SessionRecord, User


class UserRepository(Protocol):
    def seed_admin(self) -> None:
        ...

    def get_user_by_username(self, username: str) -> User | None:
        ...

    def get_member_preview(self, user_id: str) -> dict[str, Any] | None:
        ...

    def get_user_raw_by_id(self, user_id: str) -> tuple[bool, dict[str, Any] | None]:
        """
        Load user document by id (admin hierarchy checks).

        Returns ``(exists, data)`` — same semantics as ``users_col.document(id).get()``.
        """
        ...

    def create_user(
        self,
        user: User,
        allowed_datasources: list[str],
        allowed_connections: list[str] | None = None,
        allowed_tables: list[str] | None = None,
        allowed_dashboards: list[str] | None = None,
    ) -> None:
        ...

    def list_users(
        self,
        org_id: str | None = None,
        managed_by: str | None = None,
        caller_role: str | None = None,
    ) -> list[User]:
        ...

    def get_usernames_in_org(self, org_id: str) -> list[str]:
        ...

    def get_usernames_supervised_by(self, org_id: str | None, admin_username: str) -> list[str]:
        ...

    def get_user_scope(self, user_id: str) -> list[str]:
        ...

    def get_user_scope_full(self, user_id: str) -> dict[str, Any]:
        ...

    def update_user_scope(
        self,
        user_id: str,
        allowed_datasources: list[str] | None = None,
        allowed_connections: list[str] | None = None,
        allowed_tables: list[str] | None = None,
        allowed_dashboards: list[str] | None = None,
    ) -> None:
        ...

    def update_user(self, user_id: str, updates: dict[str, Any]) -> None:
        ...

    def add_assigned_application(self, user_id: str, app_id: str) -> None:
        ...

    def remove_assigned_application(self, user_id: str, app_id: str) -> None:
        ...

    def delete_user(self, user_id: str) -> None:
        ...

    def log_activity(self, log: AuditLog) -> None:
        ...

    # --- Sessions ---
    def create_session(self, session: SessionRecord) -> None:
        ...

    def get_session(self, session_id: str) -> SessionRecord | None:
        ...

    def update_session_activity(self, session_id: str, minutes: int = 60) -> None:
        ...

    def delete_session(self, session_id: str) -> None:
        ...

    # --- Teams ---
    def add_user_to_team(self, user_id: str, team_id: str) -> None:
        ...

    def remove_user_from_team(self, user_id: str, team_id: str) -> None:
        ...
