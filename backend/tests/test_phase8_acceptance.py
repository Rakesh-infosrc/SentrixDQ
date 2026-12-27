"""End-to-end Phase 8 acceptance tests (Freshness, Schema Drift, Profiling, Anomalies, Trends, Lineage, Recommendations)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.databricks_config import get_databricks_settings
from app.core.dependencies import get_current_user
from app.domain.auth_models import User, UserRole
from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, TableConfig
from app.main import create_app


def _make_user(username: str, role: UserRole, *, tables: list[str] | None = None) -> User:
    return User(
        user_id=f"uid-{username}",
        username=username,
        email=f"{username}@example.com",
        password_hash="",
        name=username,
        role=role,
        allowed_datasources=["databricks"],
        allowed_connections=["*"],
        allowed_tables=tables if tables is not None else ["*"],
        allowed_dashboards=["*"],
    )


class _InMemoryConfigStore:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], dict] = {}

    def get_table_config(self, env: str, datasource: str, table_name: str, connection_id: str | None = None):
        cfg = self.items.get((env, datasource, table_name))
        if not cfg:
            return None
        return {"config_json": dict(cfg)}

    def upsert_table_config(self, env: str, datasource: str, table_name: str, config_json: dict):
        self.items[(env, datasource, table_name)] = dict(config_json)


class _InMemoryResultsStore:
    def __init__(self, runs: list[dict]) -> None:
        self.runs = runs

    def read_last_n_days(self, env: str, datasource: str, table_name: str, days: int = 30):
        return list(self.runs)

    def read_rule_results_for_execution(self, **kwargs):
        return []


class _InMemoryAnomalyStore:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def put_anomaly(self, **kwargs):
        self.items.append(dict(kwargs))

    def list_anomalies(self, env: str, *, datasource: str | None = None, table_name: str | None = None, limit: int = 25):
        return [
            a
            for a in self.items
            if (datasource is None or a.get("datasource") == datasource)
            and (table_name is None or a.get("table_name") == table_name)
        ][:limit]


class Phase8AcceptanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env_patch = patch.dict(
            os.environ,
            {
                "PLATFORM": "databricks",
                "DATABRICKS_HOST": "https://adb-test.example.com",
                "DATABRICKS_TOKEN": "dapi_test_token",
                "DATABRICKS_HTTP_PATH": "/sql/1.0/warehouses/test",
                "DATABRICKS_DQ_CATALOG": "dq_bootstrap",
                "DATABRICKS_CONFIG_ROOT": self.temp_dir.name,
                "ENCRYPTION_KEY": Fernet.generate_key().decode(),
                "WORKSPACE_IDENTITY_ENABLED": "true",
                "DEMO_MODE": "true",
                "JWT_SECRET_KEY": "phase8-test-secret",
            },
            clear=False,
        )
        self.env_patch.start()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()

        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.admin_user = _make_user("super-admin", UserRole.SUPER_ADMIN)
        self.scoped_user = _make_user(
            "billing-analyst",
            UserRole.USER,
            tables=["wbd_catalog.wbd_schema.billing"],
        )
        self.active_user = self.admin_user

        self.app = create_app()
        self.app.dependency_overrides[get_current_user] = lambda: self.active_user
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.app.dependency_overrides.clear()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        self.env_patch.stop()
        self.temp_dir.cleanup()

    def test_freshness_sla_and_stale_detection(self) -> None:
        from app.services import advanced_dq_insights as adv

        cfg_store = _InMemoryConfigStore()
        now = datetime.now(timezone.utc)
        stale_ts = (now - timedelta(hours=30)).isoformat()
        fresh_ts = (now - timedelta(hours=2)).isoformat()

        class _FakeConn:
            def __init__(self, ts_val: str) -> None:
                self.ts_val = ts_val

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, stmt):
                sql_str = str(stmt)
                res = MagicMock()
                if "DESCRIBE DETAIL" in sql_str:
                    res.keys.return_value = ["lastModified", "sizeInBytes", "numFiles"]
                    res.fetchone.return_value = (self.ts_val, 2048, 2)
                else:
                    res.fetchone.return_value = (self.ts_val, 120)
                return res

        fake_adapter = MagicMock()
        fake_adapter.get_column_metadata.return_value = (
            ["id", "updated_at"],
            {"id": "string", "updated_at": "timestamp"},
        )
        fake_batch = SimpleNamespace(query="SELECT * FROM wbd_catalog.wbd_schema.billing", sqlalchemy_url="sqlite://")

        with patch("app.services.config_store.get_config_store", return_value=cfg_store), patch.object(
            adv,
            "_open_sql_batch",
            return_value=(fake_adapter, fake_batch, SimpleNamespace(connect=lambda: _FakeConn(stale_ts)), "databricks", adv._load_or_shell_config("databricks", "wbd_catalog.wbd_schema.billing")),
        ):
            stale_res = adv.evaluate_table_freshness(
                datasource="databricks",
                table_name="wbd_catalog.wbd_schema.billing",
                connection_id="workspace-native",
                max_age_hours=24.0,
                save_sla=True,
            )
            self.assertEqual(stale_res["status"], "STALE")
            self.assertEqual(stale_res["timestamp_column"], "updated_at")
            self.assertGreater(stale_res["age_hours"], 24.0)
            self.assertTrue(stale_res["sla_saved"])

        with patch("app.services.config_store.get_config_store", return_value=cfg_store), patch.object(
            adv,
            "_open_sql_batch",
            return_value=(fake_adapter, fake_batch, SimpleNamespace(connect=lambda: _FakeConn(fresh_ts)), "databricks", adv._load_or_shell_config("databricks", "wbd_catalog.wbd_schema.billing")),
        ):
            fresh_res = adv.evaluate_table_freshness(
                datasource="databricks",
                table_name="wbd_catalog.wbd_schema.billing",
                connection_id="workspace-native",
            )
            self.assertEqual(fresh_res["status"], "FRESH")
            self.assertEqual(fresh_res["max_age_hours"], 24.0)

    def test_schema_drift_and_impacted_rules(self) -> None:
        from app.services import advanced_dq_insights as adv

        cfg_store = _InMemoryConfigStore()
        tcfg = TableConfig(
            table_name="wbd_catalog.wbd_schema.billing",
            datasource=DatasourceType.databricks,
            execution_engine=ExecutionEngine.sql,
            connection_id="workspace-native",
            rules=[
                RuleConfig(
                    rule_id="r-legacy-amt",
                    rule_name="Legacy Fee Non-Null",
                    expectation="expect_column_values_to_not_be_null",
                    column="legacy_fee",
                    severity="HIGH",
                    kwargs={},
                )
            ],
        )
        env = get_settings().environment.value
        cfg_store.upsert_table_config(env, "databricks", "wbd_catalog.wbd_schema.billing", tcfg.model_dump(mode="json"))

        initial_cols = ["subscriber_id", "legacy_fee", "monthly_fee"]
        initial_types = {"subscriber_id": "string", "legacy_fee": "double", "monthly_fee": "double"}

        with patch("app.services.config_store.get_config_store", return_value=cfg_store), patch.object(
            adv,
            "_fetch_live_schema",
            return_value=(initial_cols, initial_types, tcfg, None),
        ):
            saved = adv.save_schema_baseline(
                datasource="databricks",
                table_name="wbd_catalog.wbd_schema.billing",
                connection_id="workspace-native",
                actor="super-admin",
            )
            self.assertEqual(saved["column_count"], 3)

        drifted_cols = ["subscriber_id", "monthly_fee", "currency"]
        drifted_types = {"subscriber_id": "string", "monthly_fee": "string", "currency": "string"}
        # Re-read updated TableConfig containing saved schema_baseline
        updated_tcfg = TableConfig.model_validate(cfg_store.items[(env, "databricks", "wbd_catalog.wbd_schema.billing")])

        with patch("app.services.config_store.get_config_store", return_value=cfg_store), patch.object(
            adv,
            "_fetch_live_schema",
            return_value=(drifted_cols, drifted_types, updated_tcfg, None),
        ):
            drift = adv.detect_table_schema_drift(
                datasource="databricks",
                table_name="wbd_catalog.wbd_schema.billing",
                connection_id="workspace-native",
            )
            self.assertTrue(drift["has_drift"])
            self.assertEqual(drift["severity"], "CRITICAL")
            self.assertEqual(drift["added_columns"], ["currency"])
            self.assertEqual(drift["removed_columns"], ["legacy_fee"])
            self.assertEqual(len(drift["type_changes"]), 1)
            self.assertEqual(drift["type_changes"][0]["column"], "monthly_fee")
            self.assertEqual(len(drift["impacted_rules"]), 1)
            self.assertEqual(drift["impacted_rules"][0]["rule_id"], "r-legacy-amt")

    def test_trends_recommendations_lineage_and_rbac(self) -> None:
        from app.services import advanced_dq_insights as adv
        from app.services.lineage_service import LineageService
        from app.services.live_profiler_service import synthesize_rules_from_prompt

        # 1. Improved prompt rule synthesis on billing columns
        prompt_rules = synthesize_rules_from_prompt(
            prompt="Check billing amount positive and customer_id not null",
            columns=["subscriber_id", "monthly_fee", "payment_status"],
            table_name="wbd_catalog.wbd_schema.billing",
        )
        exps = {r["expectation_type"] for r in prompt_rules}
        self.assertIn("expect_column_values_to_be_between", exps)
        self.assertIn("expect_column_values_to_not_be_null", exps)

        # 2. Workspace-native lineage credentials resolution & GET /api/kpi/lineage without ImportError
        with patch("app.services.lineage_service.get_secret_store") as ss_mock, patch(
            "app.services.databricks.workspace_identity.resolve_sql_credentials",
            return_value={"server_hostname": "adb.example.com", "http_path": "/sql/1.0/warehouses/x", "access_token": "tok"},
        ):
            ss_mock.return_value.load_secret.return_value = None
            svc = LineageService("databricks", "workspace-native")
            creds = svc._get_credentials()
            self.assertEqual(creds["host"], "adb.example.com")
            self.assertEqual(creds["http_path"], "/sql/1.0/warehouses/x")

        with patch("app.services.dashboard.lineage_snapshot_serving.resolve_kpi_table_lineage_no_uc", return_value={
            "upstream_ids": ["wbd_catalog.wbd_schema.raw_subs"],
            "downstream_ids": ["wbd_catalog.wbd_schema.billing_mart"],
            "lineage_cache_hit": True,
            "_lineage_meta": {"read_mode": "snapshot"},
            "neighbor_stats": {},
        }), patch("app.api.routes_kpi.get_secret_store") as kpi_ss:
            kpi_ss.return_value.load_secret.return_value = None
            with patch(
                "app.services.databricks.workspace_identity.resolve_sql_credentials",
                return_value={"http_path": "/sql/1.0/warehouses/x"},
            ):
                lin_res = self.client.get(
                    "/api/kpi/lineage?datasource=databricks&connection_id=workspace-native&table_name=wbd_catalog.wbd_schema.billing"
                )
                self.assertEqual(lin_res.status_code, 200, lin_res.text)
                self.assertEqual(lin_res.json()["downstream"][0]["table_name"], "wbd_catalog.wbd_schema.billing_mart")

        # 3. Unified Phase 8 insights endpoint + RBAC enforcement
        now = datetime.now(timezone.utc)
        runs = [
            {"execution_id": "e3", "execution_ts": now.isoformat(), "dq_score": 60.0, "failed_rules": 3},
            {"execution_id": "e2", "execution_ts": (now - timedelta(days=1)).isoformat(), "dq_score": 95.0, "failed_rules": 0},
            {"execution_id": "e1", "execution_ts": (now - timedelta(days=2)).isoformat(), "dq_score": 96.0, "failed_rules": 0},
        ]
        res_store = _InMemoryResultsStore(runs)
        anom_store = _InMemoryAnomalyStore()

        with patch.object(
            adv,
            "evaluate_table_freshness",
            return_value={
                "table_name": "wbd_catalog.wbd_schema.billing",
                "datasource": "databricks",
                "connection_id": "workspace-native",
                "status": "STALE",
                "max_age_hours": 12.0,
                "age_hours": 28.0,
                "last_updated_at": (now - timedelta(hours=28)).isoformat(),
                "timestamp_column": "updated_at",
                "signal_source": "delta_describe_detail",
                "sla_saved": False,
                "message": "Data age 28.0h exceeds 12.0h SLA.",
            },
        ), patch.object(
            adv,
            "detect_table_schema_drift",
            return_value={
                "table_name": "wbd_catalog.wbd_schema.billing",
                "datasource": "databricks",
                "connection_id": "workspace-native",
                "has_drift": False,
                "severity": "NONE",
                "baseline_source": "saved_baseline",
                "live_column_count": 3,
                "baseline_column_count": 3,
                "added_columns": [],
                "removed_columns": [],
                "type_changes": [],
                "impacted_rules": [],
                "live_columns": ["subscriber_id", "monthly_fee", "updated_at"],
                "live_types": {"subscriber_id": "string", "monthly_fee": "double", "updated_at": "timestamp"},
            },
        ), patch.object(adv, "get_results_store", return_value=res_store), patch.object(
            adv, "get_anomaly_store", return_value=anom_store
        ), patch("app.services.anomaly_detector.get_results_store", return_value=res_store), patch(
            "app.services.anomaly_detector.get_anomaly_store", return_value=anom_store
        ), patch.object(
            adv,
            "summarize_lineage_dependencies",
            return_value={
                "status": "ok",
                "upstream_tables": ["raw.subs"],
                "downstream_tables": ["mart.mrr"],
                "upstream_count": 1,
                "downstream_count": 1,
                "blast_radius": 1,
                "impact_level": "MEDIUM",
                "upstream_pipeline": None,
                "note": None,
            },
        ):
            insights_res = self.client.get(
                "/api/ai/insights/databricks/wbd_catalog.wbd_schema.billing?connection_id=workspace-native"
            )
            self.assertEqual(insights_res.status_code, 200, insights_res.text)
            payload = insights_res.json()
            self.assertEqual(payload["risk_level"], "CRITICAL")
            self.assertEqual(payload["trends"]["direction"], "DEGRADING")
            self.assertGreaterEqual(payload["trends"]["open_anomalies_count"], 1)
            self.assertTrue(len(payload["recommendations"]) >= 3)
            self.assertTrue(len(payload["recommended_rules"]) >= 2)

        # Scoped USER denied on unauthorized table across profiling, anomalies, lineage, and insights
        self.active_user = self.scoped_user
        self.assertEqual(
            self.client.get(
                "/api/ai/insights/databricks/other_catalog.secret.payroll?connection_id=workspace-native"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/tables/databricks/other_catalog.secret.payroll/anomalies/detect",
                json={"connection_id": "workspace-native"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/ai/rules/profile-live",
                json={"datasource": "databricks", "connection_id": "workspace-native", "table_name": "other_catalog.secret.payroll"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/kpi/lineage?datasource=databricks&connection_id=workspace-native&table_name=other_catalog.secret.payroll"
            ).status_code,
            403,
        )


if __name__ == "__main__":
    unittest.main()
