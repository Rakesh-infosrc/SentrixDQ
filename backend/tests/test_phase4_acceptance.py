"""End-to-end Phase 4 acceptance tests (Data Quality Execution Engine)."""

from __future__ import annotations

import concurrent.futures
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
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
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, Severity, TableConfig
from app.domain.schemas import RuleResult, RuleStatus, TableRunResult
from app.main import create_app


def _make_user(username: str, role: UserRole) -> User:
    return User(
        user_id=f"uid-{username}",
        username=username,
        email=username if "@" in username else f"{username}@example.com",
        password_hash="",
        name=username,
        role=role,
        allowed_datasources=["databricks"],
        allowed_connections=["*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


class Phase4ExecutionEngineAcceptanceTests(unittest.TestCase):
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
                "DQ_PERSIST_ASYNC": "false",
                "DATABRICKS_HOST": "adb-phase-test.cloud.databricks.com",
                "DATABRICKS_HTTP_PATH": "/sql/1.0/warehouses/test123",
                "DATABRICKS_DQ_CATALOG": "dq_bootstrap",
                "WORKSPACE_DEV_USERNAME": "owner@example.com",
                "WORKSPACE_DEV_EMAIL": "owner@example.com",
                "WORKSPACE_DEV_ACCESS_TOKEN": "dapi-obo-user-token",
                "CREDENTIALS_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
            },
            clear=False,
        )
        self._env_patch.start()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()

        import app.providers.databricks.control_plane_store as cps
        import app.providers.databricks.secrets_adapter as sa
        import app.services.databricks.workspace_connection_service as wcs
        from app.services.cache.metadata import get_metadata_cache_service

        self._orig_paths = (
            cps.CONNECTIONS_BOOTSTRAP_PATH,
            cps.CREDENTIALS_BOOTSTRAP_PATH,
            cps.CONFIGS_BOOTSTRAP_PATH,
            sa.CREDENTIALS_BOOTSTRAP_PATH,
        )
        cps.CONNECTIONS_BOOTSTRAP_PATH = tmp / "databricks_connections.json"
        cps.CREDENTIALS_BOOTSTRAP_PATH = tmp / "databricks_credentials.json.enc"
        cps.CONFIGS_BOOTSTRAP_PATH = tmp / "databricks_table_configs.json"
        sa.CREDENTIALS_BOOTSTRAP_PATH = tmp / "databricks_credentials.json.enc"
        cps._ALL_CONNS_CACHE = None
        cps._ALL_CONNS_CACHE_TS = 0.0
        sa._RUNTIME_SECRETS.clear()
        sa._VAULT_FERNET_CACHE.clear()
        wcs._WORKSPACE_ENSURED_DOC = None
        wcs._WORKSPACE_NATIVE_DISMISSED = False
        get_metadata_cache_service().clear_all()

        self.active_user = _make_user("owner@example.com", UserRole.USER)
        self.app = create_app()
        self.app.dependency_overrides[get_current_user] = lambda: self.active_user
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        import app.providers.databricks.control_plane_store as cps
        import app.providers.databricks.secrets_adapter as sa
        from app.services.cache.metadata import get_metadata_cache_service

        (
            cps.CONNECTIONS_BOOTSTRAP_PATH,
            cps.CREDENTIALS_BOOTSTRAP_PATH,
            cps.CONFIGS_BOOTSTRAP_PATH,
            sa.CREDENTIALS_BOOTSTRAP_PATH,
        ) = self._orig_paths
        cps._ALL_CONNS_CACHE = None
        cps._ALL_CONNS_CACHE_TS = 0.0
        sa._RUNTIME_SECRETS.clear()
        get_metadata_cache_service().clear_all()
        self.app.dependency_overrides.clear()
        self._env_patch.stop()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        self._tmpdir.cleanup()

    def test_phase4_filter_rules_respects_lifecycle_and_subset(self) -> None:
        from app.services.dq_runner import _filter_rules

        rules = [
            RuleConfig(
                rule_id="R-1",
                expectation="expect_column_values_to_not_be_null",
                column="id",
                severity=Severity.HIGH,
                enabled=True,
                lifecycle_status="ACTIVE",
            ),
            RuleConfig(
                rule_id="R-2",
                expectation="expect_column_values_to_be_unique",
                column="id",
                severity=Severity.MEDIUM,
                enabled=True,
                lifecycle_status="DRAFT",
            ),
            RuleConfig(
                rule_id="R-3",
                expectation="expect_column_values_to_not_be_null",
                column="amt",
                severity=Severity.LOW,
                enabled=True,
                lifecycle_status="DEPRECATED",
            ),
        ]
        self.assertEqual([r.rule_id for r in _filter_rules(rules, None)], ["R-1"])
        self.assertEqual([r.rule_id for r in _filter_rules(rules, ["R-2"])], ["R-2"])
        self.assertEqual([r.rule_id for r in _filter_rules(rules, ["R-3"])], [])

    def test_phase4_table_execution_scoring_timeout_audit_and_jobs(self) -> None:
        from app.services.dq_runner import _RuleExecutionOutcome
        from app.services.execution.sql_engine import SqlBatch

        cfg = TableConfig(
            table_name="wbd_catalog.wbd_schema.billing",
            datasource=DatasourceType.databricks,
            execution_engine=ExecutionEngine.sql,
            connection_id="workspace-native",
            rules=[
                RuleConfig(
                    rule_id="R-1",
                    rule_name="Subscriber ID Not Null",
                    expectation="expect_column_values_to_not_be_null",
                    column="subscriber_id",
                    severity=Severity.HIGH,
                    weight=2.0,
                    enabled=True,
                    lifecycle_status="ACTIVE",
                ),
                RuleConfig(
                    rule_id="R-2",
                    rule_name="Monthly Fee Range",
                    expectation="expect_column_values_to_be_between",
                    column="monthly_fee",
                    kwargs={"min_value": 0, "max_value": 500},
                    severity=Severity.MEDIUM,
                    weight=1.0,
                    enabled=True,
                    lifecycle_status="ACTIVE",
                ),
                RuleConfig(
                    rule_id="R-3",
                    rule_name="Slow Timeout Check",
                    expectation="QueryExpectations",
                    kwargs={"sql": "SELECT * FROM wbd_catalog.wbd_schema.billing"},
                    severity=Severity.LOW,
                    weight=1.0,
                    enabled=True,
                    lifecycle_status="ACTIVE",
                ),
            ],
        )

        mock_engine = MagicMock()
        mock_engine.prepare_batch.return_value = SqlBatch(
            datasource=DatasourceType.databricks,
            execution_engine=ExecutionEngine.sql,
            table_name=cfg.table_name,
            query="SELECT * FROM `wbd_catalog`.`wbd_schema`.`billing`",
            physical_columns=("subscriber_id", "monthly_fee"),
            physical_column_types={"subscriber_id": "string", "monthly_fee": "double"},
        )
        mock_engine.get_column_metadata.return_value = (
            ["subscriber_id", "monthly_fee"],
            {"subscriber_id": "string", "monthly_fee": "double"},
        )
        mock_engine.get_total_count.return_value = 100

        call_outcomes = {
            "R-1": _RuleExecutionOutcome(status="PASS", details={"execution_route": "sql"}, unexpected_count=0, total_count=100),
            "R-2": _RuleExecutionOutcome(status="FAIL", details={"execution_route": "sql"}, unexpected_count=10, total_count=100),
        }

        def _fake_route(rule, *args, **kwargs):
            if rule.rule_id == "R-3":
                raise concurrent.futures.TimeoutError("simulated query timeout")
            return call_outcomes[rule.rule_id]

        audit_events: list[tuple[str, str, dict]] = []

        with (
            patch("app.services.dq_runner.load_table_config", return_value=cfg),
            patch("app.services.dq_runner.create_execution_engine", return_value=mock_engine),
            patch("app.services.dq_runner._execute_rule_with_routing", side_effect=_fake_route),
            patch("app.services.persistence.writer.PersistenceWriter.persist", return_value=None),
            patch("app.services.post_run_queue.run_post_table_execution_tasks_sync", return_value=None),
            patch(
                "app.services.audit_service.audit_service.log_activity",
                side_effect=lambda user, action, resource_type, resource_id, details=None: audit_events.append(
                    (action, resource_id, details or {})
                ),
            ),
        ):
            exec_res = self.client.post(
                "/api/execute/table",
                json={
                    "datasource": "databricks",
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "connection_id": "workspace-native",
                    "run_mode": "manual",
                },
            )
            self.assertEqual(exec_res.status_code, 200, exec_res.text)
            body = exec_res.json()
            exec_id = body["execution_id"]

            statuses = {r["rule_id"]: r["status"] for r in body["rule_results"]}
            self.assertEqual(statuses["R-1"], "PASS")
            self.assertEqual(statuses["R-2"], "FAIL")
            self.assertEqual(statuses["R-3"], "ERROR")
            self.assertIn("timed out", body["rule_results"][2]["details"]["error"].lower())
            self.assertIsInstance(body["dq_score"], (int, float))
            self.assertEqual(body["score_denominators"]["total_active_rules"], 3)

            # Audit trail recorded execution_id and outcome counts
            self.assertTrue(
                any(act == "TABLE_EXECUTION" and rid == exec_id for act, rid, _ in audit_events),
                audit_events,
            )

            # Execution job status endpoint returns tracked run summary
            job_res = self.client.get(f"/api/execute/jobs/{exec_id}")
            self.assertEqual(job_res.status_code, 200, job_res.text)
            job = job_res.json()
            self.assertEqual(job["execution_id"], exec_id)
            self.assertEqual(job["passed_rules"], 1)
            self.assertEqual(job["failed_rules"], 1)
            self.assertEqual(job["error_rules"], 1)

            # Async execution triggers job and completes
            async_res = self.client.post(
                "/api/execute/table/async",
                json={
                    "datasource": "databricks",
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "connection_id": "workspace-native",
                    "run_mode": "manual",
                },
            )
            self.assertEqual(async_res.status_code, 200, async_res.text)
            async_job_id = async_res.json()["job_id"]
            poll_res = self.client.get(f"/api/execute/jobs/{async_job_id}")
            self.assertEqual(poll_res.status_code, 200)
            self.assertEqual(poll_res.json()["status"], "COMPLETED")

    def test_phase4_scoring_endpoints_no_shadow_and_sql_retry(self) -> None:
        # 1. Verify GET /score/latest no longer crashes from shadowed get_score_history
        with patch(
            "app.api.routes_scoring.fetch_score_history",
            return_value=[
                {
                    "execution_id": str(uuid4()),
                    "execution_ts": "2026-12-27T10:00:00+00:00",
                    "table_score": 87.5,
                    "dq_score": 87.5,
                    "metric_scores": {"completeness": 100.0},
                    "severity_scores": {"HIGH": 100.0, "MEDIUM": 75.0},
                    "score_denominators": {"total_active_rules": 2, "total_weight": 3.0},
                }
            ],
        ):
            sc_res = self.client.get(
                "/api/tables/databricks/wbd_catalog.wbd_schema.billing/score/latest",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(sc_res.status_code, 200, sc_res.text)
            self.assertEqual(sc_res.json()["table_score"], 87.5)
            self.assertEqual(sc_res.json()["total_active_rules"], 2)

        # 2. Verify DatabricksSqlClient retries once on transient session error and fails fast on SQL error
        from app.providers.databricks.sql_client import DatabricksSqlClient

        client = DatabricksSqlClient(
            server_hostname="adb.example.com",
            http_path="/sql/1.0/warehouses/wh1",
            access_token="tok",
        )
        attempts = {"n": 0}
        good_cur = MagicMock()
        good_cur.fetchall.return_value = [(1,)]
        good_cur.description = [("ok",)]

        def _connect_side_effect():
            attempts["n"] += 1
            cm = MagicMock()
            conn = MagicMock()
            if attempts["n"] == 1:
                bad_cur = MagicMock()
                bad_cur.execute.side_effect = RuntimeError("Invalid SessionHandle: session closed")
                conn.cursor.return_value.__enter__.return_value = bad_cur
            else:
                conn.cursor.return_value.__enter__.return_value = good_cur
            cm.__enter__.return_value = conn
            return cm

        with patch.object(client, "connect", side_effect=_connect_side_effect), patch("time.sleep"):
            rows = client.fetch_all("SELECT 1 AS ok")
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(rows, [{"ok": 1}])

        # Non-transient error must NOT retry
        syntax_attempts = {"n": 0}

        def _syntax_fail():
            syntax_attempts["n"] += 1
            cm = MagicMock()
            conn = MagicMock()
            bad_cur = MagicMock()
            bad_cur.execute.side_effect = RuntimeError("PARSE_SYNTAX_ERROR near FROM")
            conn.cursor.return_value.__enter__.return_value = bad_cur
            cm.__enter__.return_value = conn
            return cm

        with patch.object(client, "connect", side_effect=_syntax_fail):
            with self.assertRaises(RuntimeError):
                client.fetch_all("SELECT * FROM")
        self.assertEqual(syntax_attempts["n"], 1)

    def test_phase4_cross_connection_run_and_history_lookup(self) -> None:
        from app.providers.databricks.results_repository import (
            DatabricksResultsRepository,
            _connection_ids,
            find_run_across_connections,
        )

        with (
            patch(
                "app.services.databricks.workspace_identity.is_workspace_identity_active",
                return_value=True,
            ),
            patch(
                "app.providers.databricks.control_plane_store.bootstrap_list_connections",
                return_value=[
                    {"id": "conn-active", "is_active": True},
                    {"id": "conn-inactive", "is_active": False},
                ],
            ),
        ):
            self.assertEqual(
                _connection_ids(None),
                ["workspace-native", "conn-active", "conn-inactive"],
            )
            self.assertEqual(_connection_ids([]), [])
            self.assertEqual(_connection_ids("conn-active"), ["conn-active"])

        exec_id = str(uuid4())
        fake_repo = MagicMock()
        fake_repo.get_run.return_value = (
            {
                "execution_id": exec_id,
                "ts": "2026-12-27T10:00:00+00:00",
                "datasource": "databricks",
                "table_name": "wbd_catalog.wbd_schema.billing",
                "connection_id": "workspace-native",
                "dq_score": 100.0,
            },
            [{"rule_id": "R-1", "status": "PASS"}],
        )
        fake_repo.fetch_run_details.return_value = {
            "run_id": exec_id,
            "rule_id": "R-1",
            "table_name": "wbd_catalog.wbd_schema.billing",
            "status": "success",
            "rows_checked": 100,
            "rows_failed": 0,
        }

        with (
            patch(
                "app.providers.databricks.results_repository._connection_ids",
                return_value=["workspace-native"],
            ),
            patch.object(
                DatabricksResultsRepository,
                "for_connection",
                return_value=fake_repo,
            ),
        ):
            # Direct helper check
            found_run, found_rules = find_run_across_connections(exec_id)
            self.assertIsNotNone(found_run)
            self.assertEqual(len(found_rules), 1)

            # GET /api/results/run/{execution_id} returns 200
            res_run = self.client.get(f"/api/results/run/{exec_id}")
            self.assertEqual(res_run.status_code, 200, res_run.text)
            self.assertEqual(res_run.json()["execution_id"], exec_id)
            self.assertEqual(res_run.json()["result"]["dq_score"], 100.0)

            # GET /api/history/run/{run_id} without connection_id returns 200
            hist_run = self.client.get(f"/api/history/run/{exec_id}")
            self.assertEqual(hist_run.status_code, 200, hist_run.text)
            self.assertEqual(hist_run.json()["run_id"], exec_id)

            # Not found returns 404 (never 500)
            fake_repo.fetch_run_details.return_value = None
            missing_run = self.client.get(f"/api/history/run/{uuid4()}")
            self.assertEqual(missing_run.status_code, 404, missing_run.text)


if __name__ == "__main__":
    unittest.main()
