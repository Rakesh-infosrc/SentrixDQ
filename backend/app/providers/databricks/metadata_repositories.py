"""Databricks metadata repositories for apps, teams, access, and incidents."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.domain.access_models import AccessRequest, AccessRequestStatus, GrantedScope
from app.domain.correlation_models import CorrelationGroup
from app.domain.incident_models import ActivityType, Incident, IncidentNote, TimelineEvent
from app.domain.observability_models import App, Team
from app.providers.databricks.delta_store import DatabricksDeltaStore, store_for_connection

logger = logging.getLogger(__name__)


def _doc(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json") if hasattr(model, "model_dump") else dict(model)


class DatabricksAppRepository:
    def __init__(self) -> None:
        self._store = DatabricksDeltaStore("control", "apps", key_column="app_id")

    def _list_docs(self, connection_id: str | list[str] | None = None) -> list[dict[str, Any]]:
        from app.providers.databricks.connection_registry import normalize_scope_connection_ids

        if connection_id and connection_id != "all":
            ids = connection_id if isinstance(connection_id, list) else [connection_id]
        else:
            ids = normalize_scope_connection_ids(None)
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for cid in ids:
            try:
                store = store_for_connection(str(cid), "control", "apps", key_column="app_id")
                for doc in store.list():
                    app_id = str(doc.get("app_id") or "")
                    if app_id and app_id not in seen:
                        seen.add(app_id)
                        merged.append(doc)
            except Exception:
                continue
        if not merged and not ids:
            try:
                merged = self._store.list()
            except Exception:
                merged = []
        return merged

    def create_app(self, app: App) -> App:
        self._save(app)
        return app

    def get_app(self, app_id: str) -> App | None:
        doc = self._store.get(app_id)
        return App.model_validate(doc) if doc else None

    def list_apps(
        self,
        team_id: str | None = None,
        tags: list[str] | None = None,
        connection_id: str | list[str] | None = None,
    ) -> list[App]:
        docs = self._list_docs(connection_id)
        if team_id:
            docs = [d for d in docs if d.get("team_owner_id") == team_id]
        if tags:
            docs = [d for d in docs if set(tags).issubset(set(d.get("tags") or []))]
        if connection_id and connection_id != "all":
            ids = set(connection_id if isinstance(connection_id, list) else [connection_id])
            docs = [d for d in docs if str(d.get("connection_id") or "") in ids]
        return [App.model_validate(d) for d in docs]

    def find_app_by_table(self, connection_id: str, datasource: str, table_name: str) -> App | None:
        for app in self.list_apps(connection_id=connection_id):
            for ref in app.table_refs:
                if ref.datasource == datasource and ref.table_name == table_name:
                    return app
        return None

    def update_app(self, app_id: str, updates: dict[str, Any]) -> App | None:
        doc = self._store.get(app_id)
        if not doc:
            return None
        doc.update(updates)
        doc["updated_at"] = datetime.now(timezone.utc).isoformat()
        app = App.model_validate(doc)
        self._save(app)
        return app

    def delete_app(self, app_id: str) -> bool:
        return self._store.delete(app_id)

    def add_application_member(self, app_id: str, user_id: str) -> None:
        self._mutate_member(app_id, user_id, add=True)

    def remove_application_member(self, app_id: str, user_id: str) -> None:
        self._mutate_member(app_id, user_id, add=False)

    def _mutate_member(self, app_id: str, user_id: str, *, add: bool) -> None:
        doc = self._store.get(app_id)
        if not doc:
            return
        members = list(doc.get("application_member_ids") or [])
        if add and user_id not in members:
            members.append(user_id)
        if not add:
            members = [m for m in members if m != user_id]
        doc["application_member_ids"] = members
        self._save(App.model_validate(doc))

    def _save(self, app: App) -> None:
        doc = _doc(app)
        self._store.upsert(
            app.app_id,
            doc,
            typed_values={
                "app_id": app.app_id,
                "name": app.name,
                "connection_id": app.connection_id,
                "team_owner_id": app.team_owner_id,
                "created_at": app.created_at,
                "updated_at": app.updated_at,
            },
        )


class DatabricksTeamRepository:
    def __init__(self) -> None:
        self._store = DatabricksDeltaStore("control", "teams", key_column="team_id")

    def create_team(self, team: Team) -> Team:
        self._save(team)
        return team

    def get_team(self, team_id: str) -> Team | None:
        doc = self._store.get(team_id)
        return Team.model_validate(doc) if doc else None

    def list_teams(
        self,
        connection_ids: list[str] | None = None,
        member_id: str | None = None,
        member_email: str | None = None,
    ) -> list[Team]:
        docs = self._store.list()
        if connection_ids:
            docs = [d for d in docs if d.get("connection_id") in connection_ids]
        if member_id:
            docs = [d for d in docs if member_id in (d.get("member_ids") or [])]
        return [Team.model_validate(d) for d in docs]

    def list_teams_for_connection(self, connection_id: str | None) -> list[Team]:
        if not connection_id:
            return self.list_teams()
        return self.list_teams(connection_ids=[connection_id])

    def update_team(self, team_id: str, updates: dict[str, Any]) -> Team | None:
        doc = self._store.get(team_id)
        if not doc:
            return None
        doc.update(updates)
        doc["updated_at"] = datetime.now(timezone.utc).isoformat()
        team = Team.model_validate(doc)
        self._save(team)
        return team

    def delete_team(self, team_id: str) -> bool:
        return self._store.delete(team_id)

    def _save(self, team: Team) -> None:
        doc = _doc(team)
        self._store.upsert(
            team.team_id,
            doc,
            typed_values={
                "team_id": team.team_id,
                "name": team.name,
                "connection_id": team.connection_id,
                "member_ids": team.member_ids,
                "created_at": team.created_at,
                "updated_at": team.updated_at,
            },
        )


class DatabricksAccessRepository:
    def __init__(self) -> None:
        self._requests = DatabricksDeltaStore("control", "access_requests", key_column="request_id")
        self._grants = DatabricksDeltaStore("control", "granted_scopes", key_column="grant_id")

    def create_request(self, request: AccessRequest) -> AccessRequest:
        doc = _doc(request)
        self._requests.upsert(
            request.request_id,
            doc,
            typed_values={
                "request_id": request.request_id,
                "user_id": request.user_id,
                "status": request.status.value if hasattr(request.status, "value") else str(request.status),
                "created_at": request.created_at,
            },
        )
        return request

    def get_request(self, request_id: str) -> AccessRequest | None:
        doc = self._requests.get(request_id)
        return AccessRequest.model_validate(doc) if doc else None

    def list_requests(
        self,
        status: AccessRequestStatus | None = None,
        user_id: str | None = None,
    ) -> list[AccessRequest]:
        docs = self._requests.list()
        if status:
            status_value = status.value if hasattr(status, "value") else str(status)
            docs = [d for d in docs if d.get("status") == status_value]
        if user_id:
            docs = [d for d in docs if d.get("user_id") == user_id]
        return [AccessRequest.model_validate(d) for d in docs]

    def update_request(self, request_id: str, updates: dict[str, Any]) -> bool:
        doc = self._requests.get(request_id)
        if not doc:
            return False
        doc.update(updates)
        self.create_request(AccessRequest.model_validate(doc))
        return True

    def create_grant(self, grant: GrantedScope) -> GrantedScope:
        doc = _doc(grant)
        self._grants.upsert(
            grant.grant_id,
            doc,
            typed_values={
                "grant_id": grant.grant_id,
                "user_id": grant.user_id,
                "is_active": grant.is_active,
                "expires_at": grant.expires_at,
                "created_at": grant.created_at,
            },
        )
        return grant

    def list_active_grants_for_user(self, user_id: str) -> list[GrantedScope]:
        active: list[GrantedScope] = []
        now = datetime.now(timezone.utc)
        try:
            from app.providers.databricks.ddl import ensure_table

            ensure_table(self._grants.client, self._grants.catalog, "control", "granted_scopes")
            docs = self._grants.list()
        except Exception as exc:
            logger.warning("[access-repo] unable to query granted_scopes: %s", exc)
            return []
        for doc in docs:
            if doc.get("user_id") != user_id or not doc.get("is_active", True):
                continue
            grant = GrantedScope.model_validate(doc)
            expires_at = grant.expires_at
            if expires_at is not None:
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at <= now:
                    self.deactivate_grant(grant.grant_id)
                    continue
            active.append(grant)
        return active

    def deactivate_grant(self, grant_id: str) -> bool:
        doc = self._grants.get(grant_id)
        if not doc:
            return False
        doc["is_active"] = False
        self.create_grant(GrantedScope.model_validate(doc))
        return True


class DatabricksIncidentRepository:
    def __init__(self) -> None:
        self._incidents = DatabricksDeltaStore("results", "incidents", key_column="incident_id")
        self._groups = DatabricksDeltaStore("results", "incidents", key_column="incident_id")

    def _list_docs(self, connection_id: str | list[str] | None = None) -> list[dict[str, Any]]:
        if connection_id and connection_id != "all":
            ids = connection_id if isinstance(connection_id, list) else [connection_id]
        else:
            try:
                from app.providers.databricks.results_repository import _discover_connection_ids

                ids = _discover_connection_ids("databricks")
            except Exception:
                ids = []
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for cid in ids:
            try:
                store = store_for_connection(str(cid), "results", "incidents", key_column="incident_id")
                for doc in store.list():
                    incident_id = str(doc.get("incident_id") or "")
                    if incident_id and not incident_id.startswith("GROUP--") and incident_id not in seen:
                        seen.add(incident_id)
                        merged.append(doc)
            except Exception:
                continue
        try:
            for doc in self._incidents.list():
                incident_id = str(doc.get("incident_id") or "")
                if incident_id and not incident_id.startswith("GROUP--") and incident_id not in seen:
                    seen.add(incident_id)
                    merged.append(doc)
        except Exception:
            pass
        return merged

    def create_incident(self, incident: Incident) -> Incident:
        if not (incident.incident_id or "").strip():
            year = datetime.now(timezone.utc).year
            incident = incident.model_copy(
                update={"incident_id": f"INC-{year}-{uuid4().hex[:6].upper()}"}
            )
        self._save(incident)
        return incident

    def get_incident(self, incident_id: str) -> Incident | None:
        doc = self._incidents.get(incident_id)
        return Incident.model_validate(doc) if doc else None

    def update_incident(
        self,
        incident_id: str,
        update_data: dict[str, Any],
        user: str = "SYSTEM",
    ) -> Incident | None:
        doc = self._incidents.get(incident_id)
        if not doc:
            return None
        doc.update(update_data)
        doc["updated_at"] = datetime.now(timezone.utc).isoformat()
        incident = Incident.model_validate(doc)
        self._save(incident)
        return incident

    def list_incidents(self, **filters: Any) -> list[Incident]:
        filters = dict(filters)
        filters.pop("limit", None)
        filters.pop("time_range", None)
        connection_id = filters.pop("connection_id", None)
        docs = self._list_docs(connection_id)
        for key, value in filters.items():
            if value is not None:
                docs = [d for d in docs if d.get(key) == value]
        if connection_id and connection_id != "all":
            ids = set(connection_id if isinstance(connection_id, list) else [connection_id])
            docs = [d for d in docs if str(d.get("connection_id") or "") in ids]
        return [Incident.model_validate(d) for d in docs]

    def append_activity(
        self,
        incident_id: str,
        activity_type: Any,
        user: str,
        detail: str,
    ) -> Incident | None:
        incident = self.get_incident(incident_id)
        if not incident:
            return None
        incident.activity_timeline.append(
            TimelineEvent(
                event_type=activity_type if isinstance(activity_type, ActivityType) else str(activity_type),
                user=user,
                timestamp=datetime.now(timezone.utc),
                detail=detail,
            )
        )
        incident.updated_at = datetime.now(timezone.utc)
        self._save(incident)
        return incident

    def append_comment(self, incident_id: str, note: IncidentNote) -> Incident | None:
        incident = self.get_incident(incident_id)
        if not incident:
            return None
        incident.comments.append(note)
        incident.updated_at = datetime.now(timezone.utc)
        self._save(incident)
        return incident

    def append_work_note(self, incident_id: str, note: IncidentNote) -> Incident | None:
        incident = self.get_incident(incident_id)
        if not incident:
            return None
        incident.work_notes.append(note)
        incident.updated_at = datetime.now(timezone.utc)
        self._save(incident)
        return incident

    def find_duplicate(
        self,
        table_name: str,
        datasource: str,
        rule_id: str | None = None,
        *,
        connection_id: str | None = None,
        app_id: str | None = None,
        failure_source: str | None = None,
    ) -> Incident | None:
        for incident in self.list_incidents(table_name=table_name, datasource=datasource):
            status_val = incident.status.value if hasattr(incident.status, "value") else str(incident.status)
            if status_val in {"RESOLVED", "CLOSED"}:
                continue
            if connection_id and incident.connection_id != connection_id:
                continue
            if rule_id and incident.rule_id != rule_id:
                continue
            if app_id and incident.app_id and incident.app_id != app_id:
                continue
            return incident
        return None

    def list_recent_for_asset(
        self,
        *,
        datasource: str,
        table_name: str,
        connection_id: str | None,
        limit: int = 5,
    ) -> list[Incident]:
        incidents = [
            i for i in self.list_incidents(datasource=datasource, table_name=table_name)
            if not connection_id or i.connection_id == connection_id
        ]
        incidents.sort(key=lambda i: i.created_at, reverse=True)
        return incidents[:limit]

    def get_incident_group(self, group_id: str) -> CorrelationGroup | None:
        doc = self._groups.get(f"GROUP--{group_id}")
        return CorrelationGroup.model_validate(doc) if doc else None

    def upsert_incident_group(self, group: CorrelationGroup) -> None:
        self._groups.upsert(f"GROUP--{group.group_id}", _doc(group), typed_values={"incident_id": f"GROUP--{group.group_id}"})

    def add_incident_to_group(self, group_id: str, incident_id: str) -> None:
        group = self.get_incident_group(group_id)
        if not group:
            return
        if incident_id not in group.member_incident_ids:
            group.member_incident_ids.append(incident_id)
            group.updated_at = datetime.now(timezone.utc)
            self.upsert_incident_group(group)

    def _save(self, incident: Incident) -> None:
        doc = _doc(incident)
        self._incidents.upsert(
            incident.incident_id,
            doc,
            typed_values={
                "incident_id": incident.incident_id,
                "connection_id": incident.connection_id,
                "datasource": incident.datasource,
                "table_name": incident.table_name,
                "status": incident.status.value if hasattr(incident.status, "value") else str(incident.status),
                "severity": incident.severity.value if hasattr(incident.severity, "value") else str(incident.severity),
                "team_id": incident.team_id,
                "assigned_user": incident.assigned_user,
                "created_at": incident.created_at,
                "updated_at": incident.updated_at,
            },
        )
