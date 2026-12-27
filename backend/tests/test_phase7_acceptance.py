"""End-to-end Phase 7 acceptance tests (Governance, RBAC, Credential Protection, Access Reviews, Audit)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.databricks_config import get_databricks_settings
from app.core.dependencies import get_current_user
from app.domain.access_models import AccessRequest, AccessRequestStatus, GrantedScope
from app.domain.auth_models import AuditLog, User, UserRole
from app.main import create_app


def _make_user(
    username: str,
    role: UserRole,
    *,
    connections: list[str] | None = None,
    tables: list[str] | None = None,
) -> User:
    return User(
        user_id=f"uid-{username}",
        username=username,
        email=f"{username}@example.com",
        password_hash="",
        name=username,
        role=role,
        allowed_datasources=["databricks"],
        allowed_connections=connections if connections is not None else ["*"],
        allowed_tables=tables if tables is not None else ["*"],
        allowed_dashboards=["*"],
    )


class _InMemoryUserRepo:
    def __init__(self, initial: list[User]) -> None:
        self.users: dict[str, User] = {u.user_id: u for u in initial}
        self.audits: list[dict] = []

    def list_users(self, org_id=None, managed_by=None, caller_role=None) -> list[User]:
        out = list(self.users.values())
        if managed_by:
            out = [u for u in out if u.managed_by == managed_by or u.created_by == managed_by]
        return out

    def get_user_by_username(self, username: str) -> User | None:
        return next((u for u in self.users.values() if u.username == username), None)

    def get_user_raw_by_id(self, user_id: str):
        u = self.users.get(user_id)
        return (u is not None, u.model_dump(mode="json") if u else None)

    def create_user(self, user: User, allowed_datasources, allowed_connections=None, allowed_tables=None, allowed_dashboards=None):
        updated = user.model_copy(
            update={
                "allowed_datasources": list(allowed_datasources),
                "allowed_connections": list(allowed_connections or []),
                "allowed_tables": list(allowed_tables or []),
                "allowed_dashboards": list(allowed_dashboards or []),
            }
        )
        self.users[updated.user_id] = updated

    def update_user(self, user_id: str, updates: dict):
        u = self.users.get(user_id)
        if not u:
            return
        doc = u.model_dump()
        doc.update({k: v for k, v in updates.items() if k != "password"})
        self.users[user_id] = User(**doc)

    def delete_user(self, user_id: str) -> None:
        self.users.pop(user_id, None)

    def log_activity(self, log: AuditLog) -> None:
        self.audits.append(
            {
                "audit_id": f"aud-{len(self.audits) + 1}",
                "username": log.username,
                "action": log.action,
                "object_type": log.object_type,
                "object_id": log.object_id,
                "details": log.details,
                "timestamp": log.timestamp.isoformat(),
            }
        )

    def list_audit_logs(self, *, limit: int = 100, username=None, action=None, object_type=None):
        return list(reversed(self.audits))[:limit]


class _InMemoryAccessRepo:
    def __init__(self) -> None:
        self.requests: dict[str, AccessRequest] = {}
        self.grants: dict[str, GrantedScope] = {}

    def create_request(self, req: AccessRequest) -> AccessRequest:
        self.requests[req.request_id] = req
        return req

    def get_request(self, req_id: str) -> AccessRequest | None:
        return self.requests.get(req_id)

    def list_requests(self, status=None, user_id=None) -> list[AccessRequest]:
        out = list(self.requests.values())
        if status:
            sv = status.value if hasattr(status, "value") else str(status)
            out = [r for r in out if str(r.status.value if hasattr(r.status, "value") else r.status) == sv]
        if user_id:
            out = [r for r in out if r.user_id == user_id]
        return out

    def update_request(self, req_id: str, updates: dict) -> bool:
        r = self.requests.get(req_id)
        if not r:
            return False
        doc = r.model_dump()
        doc.update(updates)
        self.requests[req_id] = AccessRequest.model_validate(doc)
        return True

    def create_grant(self, grant: GrantedScope) -> GrantedScope:
        self.grants[grant.grant_id] = grant
        return grant

    def list_active_grants_for_user(self, user_id: str) -> list[GrantedScope]:
        return [g for g in self.grants.values() if g.user_id == user_id and g.is_active]

    def deactivate_grant(self, grant_id: str) -> None:
        g = self.grants.get(grant_id)
        if g:
            self.grants[grant_id] = g.model_copy(update={"is_active": False})


class Phase7GovernanceRbacAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        tmp = Path(self._tmpdir.name)
        self._env_patch = patch.dict(
            os.environ,
            {
                "PLATFORM": "databricks",
                "ENVIRONMENT": "PROD",
                "DISABLE_AUTH": "false",
                "WORKSPACE_IDENTITY_ENABLED": "true",
                "WORKSPACE_IDENTITY_DEV_SIMULATE": "true",
                "DATABRICKS_JSON_BOOTSTRAP": "true",
                "USE_LOCAL_SECRETS": "true",
                "DQ_ASYNC_POST_RUN": "false",
                "DATABRICKS_HOST": "https://adb-test.example.databricks.com",
                "DATABRICKS_HTTP_PATH": "/sql/1.0/warehouses/wh1",
                "DATABRICKS_TOKEN": "tok-test",
                "DATABRICKS_DQ_CATALOG": "dq_bootstrap",
                "CREDENTIALS_MASTER_KEY": Fernet.generate_key().decode("ascii"),
                "DATABRICKS_CONNECTIONS_FILE": str(tmp / "databricks_connections.json"),
                "DATABRICKS_CREDENTIALS_FILE": str(tmp / "databricks_credentials.json"),
                "CONFIG_DATA_PATH": str(tmp / "configs"),
                "POSTGRES_URL": "",
                "LAKEBASE_ENDPOINT": "",
                "PGHOST": "",
            },
            clear=False,
        )
        self._env_patch.start()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.app = create_app()
        self.super_admin = _make_user("super-admin", UserRole.SUPER_ADMIN)
        self.tenant_admin = _make_user("tenant-admin", UserRole.ADMIN, connections=["workspace-native"], tables=["wbd_catalog.wbd_schema.*"])
        self.scoped_user = _make_user("scoped-user", UserRole.USER, connections=["workspace-native"], tables=["wbd_catalog.wbd_schema.billing"])
        self.active_user = self.super_admin
        self.app.dependency_overrides[get_current_user] = lambda: self.active_user
        self.client = TestClient(self.app)
        self.user_repo = _InMemoryUserRepo([self.super_admin, self.tenant_admin, self.scoped_user])
        self.access_repo = _InMemoryAccessRepo()
        self.actions_dir = tmp / "actions"
        self.actions_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.app.dependency_overrides.clear()
        self._env_patch.stop()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        self._tmpdir.cleanup()

    def test_phase7_user_rbac_credential_masking_access_review_and_audit(self) -> None:
        fake_conn_store = SimpleNamespace(
            get_connection=lambda ds, cid: {"id": cid, "datasource": ds, "connection_name": cid},
            list_connections=lambda ds: [{"id": "workspace-native", "datasource": "databricks", "connection_name": "workspace-native"}] if ds == "databricks" else [],
        )
        fake_team_repo = SimpleNamespace(get_team=lambda tid: None)

        with (
            patch("app.api.routes_users.get_user_repository", return_value=self.user_repo),
            patch("app.api.routes_access.get_user_repository", return_value=self.user_repo),
            patch("app.api.routes_access.get_access_repository", return_value=self.access_repo),
            patch("app.core.container.get_access_repository", return_value=self.access_repo),
            patch("app.core.container.get_team_repository", return_value=fake_team_repo),
            patch("app.core.container.get_user_repository", return_value=self.user_repo),
            patch("app.services.platform.store_factory.get_connections_store", return_value=fake_conn_store),
            patch("app.services.actions_engine._state_dir", return_value=self.actions_dir),
            patch("app.services.audit_service.audit_service.log_activity", side_effect=lambda user, action, resource_type, resource_id, details=None: self.user_repo.log_activity(AuditLog(username=user.username, action=action, object_type=resource_type, object_id=resource_id, details=str(details or "")))),
        ):
            # 1. Super Admin creates user & updates role without wiping scopes
            c_res = self.client.post(
                "/api/admin/users",
                json={
                    "username": "analyst1",
                    "email": "analyst1@example.com",
                    "name": "Analyst One",
                    "password": "Password123!",
                    "role": "USER",
                    "allowed_connections": ["workspace-native"],
                    "allowed_tables": ["wbd_catalog.wbd_schema.billing"],
                },
            )
            self.assertEqual(c_res.status_code, 201, c_res.text)
            analyst_id = c_res.json()["user_id"]
            self.assertNotIn("password_hash", c_res.json())

            u_res = self.client.patch(f"/api/admin/users/{analyst_id}", json={"name": "Analyst Updated"})
            self.assertEqual(u_res.status_code, 200, u_res.text)
            self.assertEqual(u_res.json()["allowed_tables"], ["wbd_catalog.wbd_schema.billing"])

            # 2. Credential masking on /api/actions
            act_res = self.client.post(
                "/api/actions",
                json={
                    "name": "Masked Secret Webhook",
                    "action_type": "pagerduty",
                    "table_name": "*",
                    "condition": "failed_rules > 0",
                    "routing_key": "pd-secret-routing-key-9876",
                    "password": "super-secret-password",
                    "target_url": "https://events.pagerduty.com/v2/enqueue?token=secret",
                },
            )
            self.assertEqual(act_res.status_code, 200, act_res.text)
            self.assertEqual(act_res.json()["password"], "********")
            self.assertEqual(act_res.json()["routing_key"], "****9876")
            self.assertNotIn("token=secret", act_res.json()["target_url"])

            list_act = self.client.get("/api/actions")
            self.assertEqual(list_act.status_code, 200)
            self.assertEqual(list_act.json()["items"][0]["password"], "********")

            # 3. Scoped USER enforcement: denied on admin endpoints, global actions, and unauthorized tables
            self.active_user = self.scoped_user
            self.assertEqual(self.client.get("/api/admin/users").status_code, 403)
            self.assertEqual(self.client.get("/api/admin/audit-logs").status_code, 403)
            self.assertEqual(self.client.get("/api/access/requests").status_code, 403)
            self.assertEqual(
                self.client.post(
                    "/api/actions",
                    json={"name": "Global Hijack", "action_type": "webhook", "table_name": "*", "target_url": "https://evil.example.com"},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.get("/api/history/table/other_catalog.secret.payroll?connection_id=workspace-native").status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/api/tables/databricks/other_catalog.secret.payroll/quarantine/run",
                    json={"connection_id": "workspace-native"},
                ).status_code,
                403,
            )

            # 4. Scoped USER requests access & inspects explain
            req_res = self.client.post(
                "/api/access/request",
                json={
                    "requested_scope": {"datasource": "databricks", "connection_id": "workspace-native", "table": "wbd_catalog.wbd_schema.orders"},
                    "reason": "Need audit visibility",
                    "duration_days": 7,
                },
            )
            self.assertEqual(req_res.status_code, 200, req_res.text)
            request_id = req_res.json()["request_id"]
            self.assertEqual(self.client.get("/api/access/explain").status_code, 200)

            # 5. Admin cannot escalate to SUPER_ADMIN, can approve/revoke access reviews & read audit logs
            self.active_user = self.tenant_admin
            self.assertEqual(
                self.client.patch(f"/api/admin/users/{analyst_id}", json={"role": "SUPER_ADMIN"}).status_code,
                403,
            )
            rev_res = self.client.post(
                f"/api/access/requests/{request_id}/review",
                json={"status": "APPROVED", "admin_comment": "Approved for 7d"},
            )
            self.assertEqual(rev_res.status_code, 200, rev_res.text)
            reviews = self.client.get("/api/access/reviews")
            self.assertEqual(reviews.status_code, 200)
            self.assertEqual(len(reviews.json()), 1)
            grant_id = reviews.json()[0]["grant"]["grant_id"]

            revoke_res = self.client.post("/api/access/reviews/revoke", json=[grant_id])
            self.assertEqual(revoke_res.status_code, 200, revoke_res.text)
            self.assertEqual(len(self.client.get("/api/access/reviews").json()), 0)

            audit_res = self.client.get("/api/admin/audit-logs")
            self.assertEqual(audit_res.status_code, 200, audit_res.text)
            self.assertGreaterEqual(audit_res.json()["count"], 5)


if __name__ == "__main__":
    unittest.main()
