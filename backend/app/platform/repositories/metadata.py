"""
Observability metadata repository contracts (apps, teams, access, incidents).
"""

from __future__ import annotations

from typing import Any, Protocol

from app.domain.access_models import AccessRequest, AccessRequestStatus, GrantedScope
from app.domain.correlation_models import CorrelationGroup
from app.domain.incident_models import Incident, IncidentNote
from app.domain.observability_models import App, Team


class AppRepository(Protocol):
    def create_app(self, app: App) -> App: ...

    def get_app(self, app_id: str) -> App | None: ...

    def list_apps(
        self,
        team_id: str | None = None,
        tags: list[str] | None = None,
        connection_id: str | list[str] | None = None,
    ) -> list[App]: ...

    def find_app_by_table(self, connection_id: str, datasource: str, table_name: str) -> App | None: ...

    def update_app(self, app_id: str, updates: dict[str, Any]) -> App | None: ...

    def delete_app(self, app_id: str) -> bool: ...

    def add_application_member(self, app_id: str, user_id: str) -> None: ...

    def remove_application_member(self, app_id: str, user_id: str) -> None: ...


class TeamRepository(Protocol):
    def create_team(self, team: Team) -> Team: ...

    def get_team(self, team_id: str) -> Team | None: ...

    def list_teams(
        self,
        connection_ids: list[str] | None = None,
        member_id: str | None = None,
        member_email: str | None = None,
    ) -> list[Team]: ...

    def list_teams_for_connection(self, connection_id: str | None) -> list[Team]: ...

    def update_team(self, team_id: str, updates: dict[str, Any]) -> Team | None: ...

    def delete_team(self, team_id: str) -> bool: ...


class AccessRepository(Protocol):
    def create_request(self, request: AccessRequest) -> AccessRequest: ...

    def get_request(self, request_id: str) -> AccessRequest | None: ...

    def list_requests(
        self,
        status: AccessRequestStatus | None = None,
        user_id: str | None = None,
    ) -> list[AccessRequest]: ...

    def update_request(self, request_id: str, updates: dict[str, Any]) -> bool: ...

    def create_grant(self, grant: GrantedScope) -> GrantedScope: ...

    def list_active_grants_for_user(self, user_id: str) -> list[GrantedScope]: ...

    def deactivate_grant(self, grant_id: str) -> bool: ...


class IncidentRepository(Protocol):
    def create_incident(self, incident: Incident) -> Incident: ...

    def get_incident(self, incident_id: str) -> Incident | None: ...

    def update_incident(
        self,
        incident_id: str,
        update_data: dict[str, Any],
        user: str = "SYSTEM",
    ) -> Incident | None: ...

    def list_incidents(self, **filters: Any) -> list[Incident]: ...

    def append_activity(
        self,
        incident_id: str,
        activity_type: Any,
        user: str,
        detail: str,
    ) -> Incident | None: ...

    def append_comment(self, incident_id: str, note: IncidentNote) -> Incident | None: ...

    def append_work_note(self, incident_id: str, note: IncidentNote) -> Incident | None: ...

    def find_duplicate(
        self,
        table_name: str,
        datasource: str,
        rule_id: str,
        *,
        connection_id: str | None = None,
    ) -> Incident | None: ...

    def list_recent_for_asset(
        self,
        *,
        datasource: str,
        table_name: str,
        connection_id: str | None,
        limit: int = 5,
    ) -> list[Incident]: ...

    def get_incident_group(self, group_id: str) -> CorrelationGroup | None: ...

    def upsert_incident_group(self, group: CorrelationGroup) -> None: ...

    def add_incident_to_group(self, group_id: str, incident_id: str) -> None: ...
