"""End-to-end Phase 6 acceptance tests (Alerts, Incidents, Assignment, Remediation, Audit)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.databricks_config import get_databricks_settings
from app.core.dependencies import get_current_user
from app.domain.auth_models import User, UserRole
from app.domain.incident_models import Incident, IncidentStatus
from app.domain.models import DatasourceType
from app.domain.schemas import ExecutionRequest, RuleResult, RuleStatus, RunMode, TableRunResult
from app.main import create_app


def _make_user(username: str, role: UserRole) -> User:
    return User(
        user_id=f"uid-{username}",
        username=username,
        email=f"{username}@example.com",
        password_hash="",
        name=username,
        role=role,
        allowed_datasources=["databricks"],
        allowed_connections=["*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


class _InMemoryIncidentStore:
    def __init__(self) -> None:
        self.items: dict[str, Incident] = {}

    def create_incident(self, incident: Incident) -> Incident:
        iid = incident.incident_id or f"INC-2026-{uuid4().hex[:6].upper()}"
        created = incident.model_copy(update={"incident_id": iid})
        self.items[iid] = created
        return created

    def get_incident(self, incident_id: str) -> Incident | None:
        return self.items.get(incident_id)

    def update_incident(self, incident_id: str, update_data: dict, user: str = "SYSTEM") -> Incident | None:
        cur = self.items.get(incident_id)
        if not cur:
            return None
        doc = cur.model_dump()
        doc.update(update_data)
        updated = Incident.model_validate(doc)
        self.items[incident_id] = updated
        return updated

    def list_incidents(self, **filters) -> list[Incident]:
        out = list(self.items.values())
        for k, v in filters.items():
            if v is not None and k not in {"limit", "time_range"}:
                out = [i for i in out if getattr(i, k, None) == v]
        return out

    def append_activity(self, incident_id: str, activity_type, user: str, detail: str) -> Incident | None:
        from datetime import datetime, timezone
        from app.domain.incident_models import TimelineEvent

        cur = self.items.get(incident_id)
        if not cur:
            return None
        tl = list(cur.activity_timeline) + [
            TimelineEvent(event_type=activity_type, user=user, timestamp=datetime.now(timezone.utc), detail=detail)
        ]
        cur = cur.model_copy(update={"activity_timeline": tl})
        self.items[incident_id] = cur
        return cur

    def append_comment(self, incident_id: str, note) -> Incident | None:
        cur = self.items.get(incident_id)
        if not cur:
            return None
        cur = cur.model_copy(update={"comments": list(cur.comments) + [note]})
        self.items[incident_id] = cur
        return cur

    def append_work_note(self, incident_id: str, note) -> Incident | None:
        cur = self.items.get(incident_id)
        if not cur:
            return None
        cur = cur.model_copy(update={"work_notes": list(cur.work_notes) + [note]})
        self.items[incident_id] = cur
        return cur

    def find_duplicate(
        self,
        table_name: str,
        datasource: str,
        rule_id: str | None = None,
        *,
        connection_id: str | None = None,
        app_id: str | None = None,
        failure_source: str | None = None,
    ):
        for inc in self.items.values():
            st = inc.status.value if hasattr(inc.status, "value") else str(inc.status)
            if st in {"RESOLVED", "CLOSED"}:
                continue
            if inc.table_name == table_name and inc.datasource == datasource:
                if rule_id and inc.rule_id != rule_id:
                    continue
                if not connection_id or inc.connection_id == connection_id:
                    return inc
        return None

    def list_recent_for_asset(self, **kwargs):
        return list(self.items.values())[:5]


class Phase6AlertsIncidentsAcceptanceTests(unittest.TestCase):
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
        self.current_user = _make_user("admin-user", UserRole.SUPER_ADMIN)
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)
        self.inc_store = _InMemoryIncidentStore()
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

    def test_phase6_alert_thresholds_detection_incident_remediation_and_audit(self) -> None:
        from app.services.alert_engine import alert_engine
        from app.services.incident_service_v2 import incident_service_v2

        audit_records: list[tuple[str, str, dict]] = []
        empty_apps = SimpleNamespace(
            list_apps=lambda **kw: [],
            get_app=lambda aid: None,
            find_app_by_table=lambda *a, **kw: None,
        )
        empty_teams = SimpleNamespace(
            list_teams=lambda **kw: [],
            list_teams_for_connection=lambda cid: [],
            get_team=lambda tid: None,
        )
        fake_summary = SimpleNamespace(get_summary=lambda *a, **kw: {"latest_dq_score": 70.0, "fail_count_24h": 1})
        fake_users = SimpleNamespace(list_users=lambda **kw: [self.current_user])

        with (
            patch("app.services.actions_engine._state_dir", return_value=self.actions_dir),
            patch("app.services.alert_engine.get_incident_repository", return_value=self.inc_store),
            patch("app.services.alert_engine.get_app_repository", return_value=empty_apps),
            patch.object(incident_service_v2, "_incidents", self.inc_store),
            patch.object(incident_service_v2, "_apps", empty_apps),
            patch.object(incident_service_v2, "_teams", empty_teams),
            patch.object(incident_service_v2, "user_store", fake_users),
            patch.object(incident_service_v2.lineage_service, "get_lineage_for_table", return_value={}),
            patch("app.providers.databricks.delta_store.DatabricksDeltaStore.list", return_value=[]),
            patch("app.services.incident_service_v2.get_summary_store", return_value=fake_summary),
            patch("app.services.incident_service_v2.risk_engine_v2.get_asset_risk", return_value={"risk_score": 45.0}),
            patch(
                "app.services.audit_service.audit_service.log_activity",
                side_effect=lambda user, action, resource_type, resource_id, details=None: audit_records.append(
                    (action, resource_id, details if isinstance(details, dict) else {"raw": details})
                ),
            ),
        ):
            # 1. Configure alert threshold / pipeline gate policy
            pol_res = self.client.post(
                "/api/actions",
                json={
                    "name": "Phase 6 Gate Policy",
                    "action_type": "fail_pipeline",
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "condition": "failed_rules > 0 or dq_score < 95",
                    "cooldown_minutes": 15,
                    "enabled": True,
                },
            )
            self.assertEqual(pol_res.status_code, 200, pol_res.text)
            action_id = pol_res.json()["action_id"]
            self.assertTrue(any(a == "SAVE_ALERT_POLICY" for a, _, _ in audit_records))

            # Evaluate gate on failed metrics -> 409 + FIRED event recorded
            failed_run = TableRunResult(
                execution_id=uuid4(),
                execution_ts=datetime.now(timezone.utc),
                datasource=DatasourceType.databricks,
                table_name="wbd_catalog.wbd_schema.billing",
                dq_score=70.0,
                table_score=70.0,
                rule_results=[
                    RuleResult(
                        rule_id="R-1",
                        status=RuleStatus.FAIL,
                        expectation="expect_column_values_to_not_be_null",
                        unexpected_count=12,
                        total_count=100,
                    )
                ],
            )
            with patch("app.services.dq_runner.run_table_checks", return_value=failed_run):
                gate_res = self.client.post(
                    "/api/actions/gate/databricks/wbd_catalog.wbd_schema.billing",
                    params={"connection_id": "workspace-native", "fail_on_error": "true"},
                )
            self.assertEqual(gate_res.status_code, 409, gate_res.text)
            events_res = self.client.get("/api/actions/events")
            self.assertEqual(events_res.status_code, 200)
            self.assertEqual(events_res.json()["items"][0]["status"], "FIRED")

            # 2. Automatic failure detection creates incident cleanly (no team crash) & deduplicates
            req = ExecutionRequest(
                datasource=DatasourceType.databricks,
                table_name="wbd_catalog.wbd_schema.billing",
                connection_id="workspace-native",
                run_mode=RunMode.full,
            )
            alert_engine.process_run_results(req, failed_run)
            self.assertEqual(len(self.inc_store.items), 1)
            auto_inc = next(iter(self.inc_store.items.values()))
            self.assertTrue(auto_inc.incident_id.startswith("INC-"))
            self.assertEqual(auto_inc.team_id, "UNASSIGNED")

            # Second failure deduplicates onto the same incident
            alert_engine.process_run_results(req, failed_run)
            self.assertEqual(len(self.inc_store.items), 1)

            # 3. Preview, Assign, Investigate, Remediate, Resolve & Audit
            prev_res = self.client.post(
                "/api/incidents/v2/preview",
                json={
                    "connection_id": "workspace-native",
                    "datasource": "databricks",
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "rule_id": "R-1",
                },
            )
            self.assertEqual(prev_res.status_code, 200, prev_res.text)
            self.assertIsNotNone(prev_res.json()["duplicate_incident"])

            users_res = self.client.get("/api/incidents/v2/assignable-users?connection_id=workspace-native")
            self.assertEqual(users_res.status_code, 200)
            self.assertTrue(any(u["username"] == "admin-user" for u in users_res.json()))

            assign_res = self.client.post(
                f"/api/incidents/v2/{auto_inc.incident_id}/assign",
                json={"assigned_user": "admin-user"},
            )
            self.assertEqual(assign_res.status_code, 200, assign_res.text)
            self.assertEqual(assign_res.json()["assigned_user"], "admin-user")

            inv_res = self.client.patch(
                f"/api/incidents/v2/{auto_inc.incident_id}",
                json={"status": "INVESTIGATING"},
            )
            self.assertEqual(inv_res.status_code, 200, inv_res.text)
            self.assertEqual(inv_res.json()["status"], "INVESTIGATING")

            note_res = self.client.post(
                f"/api/incidents/v2/{auto_inc.incident_id}/work-note",
                json={"note": "Identified upstream null batch in partition 2026-12-27."},
            )
            self.assertEqual(note_res.status_code, 200, note_res.text)
            self.assertEqual(len(note_res.json()["work_notes"]), 1)

            rem_res = self.client.post(
                f"/api/incidents/v2/{auto_inc.incident_id}/remediate",
                json={
                    "remediation_action": "Backfilled missing subscriber_id rows and re-ran table scan.",
                    "status": "RESOLVED",
                    "work_note": "Verified 100% pass rate post-backfill.",
                },
            )
            self.assertEqual(rem_res.status_code, 200, rem_res.text)
            rem_body = rem_res.json()
            self.assertEqual(rem_body["status"], "RESOLVED")
            self.assertIn("Backfilled", rem_body["fix_explanation"])
            self.assertIsNotNone(rem_body["resolved_at"])
            self.assertGreaterEqual(len(rem_body["activity_timeline"]), 4)

            audit_res = self.client.get("/api/incidents/v2/audit")
            self.assertEqual(audit_res.status_code, 200, audit_res.text)
            self.assertGreaterEqual(len(audit_res.json()["items"]), 1)
            self.assertTrue(any(a == "REMEDIATE_INCIDENT" for a, _, _ in audit_records))

            del_res = self.client.delete(f"/api/actions/{action_id}")
            self.assertEqual(del_res.status_code, 200, del_res.text)


if __name__ == "__main__":
    unittest.main()
