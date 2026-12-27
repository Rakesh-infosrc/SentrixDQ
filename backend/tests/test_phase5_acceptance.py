"""End-to-end Phase 5 acceptance tests (Monitoring, Dashboards, Scorecards, Reporting)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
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


class Phase5MonitoringAcceptanceTests(unittest.TestCase):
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

    def tearDown(self) -> None:
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.app.dependency_overrides.clear()
        self._env_patch.stop()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        self._tmpdir.cleanup()

    def test_phase5_scoring_routes_not_shadowed_and_hydrate_breakdown(self) -> None:
        exec_id = str(uuid4())
        run_meta = {
            "table_score": 92.5,
            "metric_scores": {"completeness": 100.0, "volume": 85.0},
            "severity_scores": {"HIGH": 100.0, "MEDIUM": 85.0},
            "score_denominators": {"total_active_rules": 2, "total_weight": 3.0},
        }
        rule_rows = [
            {
                "rule_id": "R-1",
                "status": "PASS",
                "unexpected_count": 0,
                "total_count": 100,
                "details": {"rule_score": 100.0, "pass_ratio": 1.0},
            },
            {
                "rule_id": "R-2",
                "status": "FAIL",
                "unexpected_count": 15,
                "total_count": 100,
                "details": {"rule_score": 85.0, "pass_ratio": 0.85, "expected_value": ">= 0", "actual_value": "-1"},
            },
        ]

        with (
            patch(
                "app.api.routes_scoring.fetch_score_history",
                return_value=[
                    {
                        "execution_id": exec_id,
                        "execution_ts": "2026-12-27T12:00:00+00:00",
                        "dq_score": 92.5,
                    }
                ],
            ),
            patch(
                "app.services.results_store.get_run",
                return_value=(
                    {"execution_id": exec_id, "metadata": run_meta},
                    rule_rows,
                ),
            ),
            patch(
                "app.api.routes_scoring.get_table_history",
                return_value=[{"execution_id": exec_id, "ts": "2026-12-27T12:00:00+00:00"}],
            ),
            patch("app.api.routes_scoring.load_table_config", return_value=None),
        ):
            # 1. /score/latest hydrates breakdown from get_run metadata
            res_latest = self.client.get(
                "/api/tables/databricks/wbd_catalog.wbd_schema.billing/score/latest",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(res_latest.status_code, 200, res_latest.text)
            body = res_latest.json()
            self.assertEqual(body["table_score"], 92.5)
            self.assertEqual(body["metric_scores"], {"completeness": 100.0, "volume": 85.0})
            self.assertEqual(body["total_active_rules"], 2)

            # 2. /rules/scores/latest hits scoring_router (NOT shadowed by rules/{rule_id}/latest)
            res_rules = self.client.get(
                "/api/tables/databricks/wbd_catalog.wbd_schema.billing/rules/scores/latest",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(res_rules.status_code, 200, res_rules.text)
            rules_body = res_rules.json()
            self.assertEqual(rules_body["execution_id"], exec_id)
            self.assertEqual(len(rules_body["rules"]), 2)
            self.assertEqual(rules_body["rules"][1]["rule_score"], 85.0)

    def test_phase5_governance_keeps_executed_assets_and_accurate_failure_count(self) -> None:
        from app.services.dashboard.governance_serving import build_governance_hub_payload

        fake_summaries = [
            {
                "datasource": "databricks",
                "table_name": "wbd_catalog.wbd_schema.billing",
                "connection_id": "workspace-native",
                "latest_execution_id": str(uuid4()),
                "latest_ts": "2026-12-27T14:00:00+00:00",
                "latest_dq_score": 100.0,
                "fail_count_24h": 0,
                "rules_failed": 0,
                "rules_total": 0,
                "last_run_status": "SUCCESS",
            },
            {
                "datasource": "databricks",
                "table_name": "wbd_catalog.wbd_schema.orders",
                "connection_id": "workspace-native",
                "latest_execution_id": str(uuid4()),
                "latest_ts": "2026-12-27T14:00:00+00:00",
                "latest_dq_score": 75.0,
                "fail_count_24h": 2,
                "last_failure_at": "2026-12-27T14:00:00+00:00",
                "rules_failed": 2,
                "rules_total": 4,
                "last_run_status": "FAIL",
            },
        ]

        summary_store = SimpleNamespace(list_summaries=lambda env, connection_id=None: list(fake_summaries))
        config_store = SimpleNamespace(list_tables_by_connection=lambda env, ids: [])

        with (
            patch(
                "app.services.platform.store_factory.get_summary_store",
                return_value=summary_store,
            ),
            patch(
                "app.services.platform.store_factory.get_config_store",
                return_value=config_store,
            ),
        ):
            payload_all = build_governance_hub_payload(
                env="PROD",
                active_ids=["workspace-native"],
                mode="all",
                failure_hours=24,
                current_user=self.current_user,
            )
        # Executed healthy asset without current rules stays visible in mode='all'
        self.assertEqual(len(payload_all["assets"]), 2)
        self.assertEqual(payload_all["summary"]["monitored_tables"], 2)
        self.assertEqual(payload_all["summary"]["failure_tables"], 1)


if __name__ == "__main__":
    unittest.main()
