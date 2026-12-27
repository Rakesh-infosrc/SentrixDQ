"""End-to-end Phase 3 acceptance tests (Data Quality Rule Management)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        email=username if "@" in username else f"{username}@example.com",
        password_hash="",
        name=username,
        role=role,
        allowed_datasources=["databricks"],
        allowed_connections=["*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


class Phase3RuleManagementAcceptanceTests(unittest.TestCase):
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

        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.active_user = _make_user("owner@example.com", UserRole.USER)
        self.app = create_app()
        self.app.dependency_overrides[get_current_user] = lambda: self.active_user
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        import app.providers.databricks.control_plane_store as cps
        import app.providers.databricks.secrets_adapter as sa

        (
            cps.CONNECTIONS_BOOTSTRAP_PATH,
            cps.CREDENTIALS_BOOTSTRAP_PATH,
            cps.CONFIGS_BOOTSTRAP_PATH,
            sa.CREDENTIALS_BOOTSTRAP_PATH,
        ) = self._orig_paths
        cps._ALL_CONNS_CACHE = None
        cps._ALL_CONNS_CACHE_TS = 0.0
        sa._RUNTIME_SECRETS.clear()
        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.app.dependency_overrides.clear()
        self._env_patch.stop()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        self._tmpdir.cleanup()

    def test_phase3_validate_all_rule_categories_and_sql_safety(self) -> None:
        # Null check
        r_null = self.client.post(
            "/api/tables/validate-rule",
            json={"expectation": "expect_column_values_to_not_be_null", "column": "subscriber_id", "kwargs": {}},
        )
        self.assertEqual(r_null.status_code, 200)
        self.assertTrue(r_null.json()["valid"], r_null.json())

        # Uniqueness check
        r_uniq = self.client.post(
            "/api/tables/validate-rule",
            json={"expectation": "expect_column_values_to_be_unique", "column": "subscriber_id", "kwargs": {}},
        )
        self.assertEqual(r_uniq.status_code, 200)
        self.assertTrue(r_uniq.json()["valid"], r_uniq.json())

        # Validity regex check (valid vs malformed regex)
        r_regex_ok = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_column_values_to_match_regex",
                "column": "payment_method",
                "kwargs": {"regex": "^(card|ach|paypal)$"},
            },
        )
        self.assertTrue(r_regex_ok.json()["valid"], r_regex_ok.json())

        r_regex_bad = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_column_values_to_match_regex",
                "column": "payment_method",
                "kwargs": {"regex": "[unclosed"},
            },
        )
        self.assertFalse(r_regex_bad.json()["valid"])

        # Range check (valid vs min_value > max_value)
        r_range_ok = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_column_values_to_be_between",
                "column": "monthly_fee",
                "kwargs": {"min_value": 0, "max_value": 500},
            },
        )
        self.assertTrue(r_range_ok.json()["valid"], r_range_ok.json())

        r_range_bad = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_column_values_to_be_between",
                "column": "monthly_fee",
                "kwargs": {"min_value": 500, "max_value": 10},
            },
        )
        self.assertFalse(r_range_bad.json()["valid"])

        # Referential check (extended native SQL DQX rule must be accepted + invalid identifier rejected)
        r_fk_ok = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_foreign_key_values_to_exist",
                "column": "subscriber_id",
                "kwargs": {
                    "ref_table": "wbd_catalog.wbd_schema.customer_360",
                    "ref_column": "subscriber_id",
                },
            },
        )
        self.assertEqual(r_fk_ok.status_code, 200)
        self.assertTrue(r_fk_ok.json()["valid"], r_fk_ok.json())

        r_fk_bad = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "expect_foreign_key_values_to_exist",
                "column": "subscriber_id",
                "kwargs": {
                    "ref_table": "bad_tbl; DROP TABLE users",
                    "ref_column": "subscriber_id",
                },
            },
        )
        self.assertFalse(r_fk_bad.json()["valid"])

        # Custom SQL checks (read-only SELECT valid; empty/DML/DDL/unbalanced braces invalid)
        r_sql_ok = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "QueryExpectations",
                "kwargs": {"sql": "SELECT * FROM wbd_catalog.wbd_schema.billing WHERE monthly_fee < 0"},
            },
        )
        self.assertTrue(r_sql_ok.json()["valid"], r_sql_ok.json())

        r_sql_dml = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "QueryExpectations",
                "kwargs": {"sql": "DELETE FROM wbd_catalog.wbd_schema.billing"},
            },
        )
        self.assertFalse(r_sql_dml.json()["valid"])

        r_sql_brace = self.client.post(
            "/api/tables/validate-rule",
            json={
                "expectation": "UnexpectedRowsExpectation",
                "kwargs": {"unexpected_rows_query": "SELECT * FROM t WHERE dt = '{{run_date'"},
            },
        )
        self.assertFalse(r_sql_brace.json()["valid"])

    def test_phase3_rule_crud_versioning_lifecycle_and_rbac(self) -> None:
        table = "wbd_catalog.wbd_schema.billing"
        with (
            patch("app.providers.databricks.control_plane_store.write_table_config_delta", return_value=True),
            patch("app.providers.databricks.control_plane_store.delete_rule_rows", return_value=None),
        ):
            # 1. Create a DRAFT rule assigned to a column
            create_res = self.client.post(
                f"/api/tables/databricks/{table}/rules",
                params={"connection_id": "workspace-native"},
                json={
                    "rule_id": "",
                    "expectation": "expect_column_values_to_be_between",
                    "category": "Numeric & Range",
                    "column": "monthly_fee",
                    "kwargs": {"min_value": 0, "max_value": 999},
                    "severity": "HIGH",
                    "weight": 2.0,
                    "enabled": True,
                    "lifecycle_status": "DRAFT",
                },
            )
            self.assertEqual(create_res.status_code, 200, create_res.text)
            created_rule = create_res.json()["rule"]
            rid = created_rule["rule_id"]
            self.assertTrue(rid.startswith("R-"), created_rule)
            self.assertEqual(created_rule["version"], 1)
            self.assertEqual(created_rule["lifecycle_status"], "DRAFT")
            self.assertEqual(created_rule["created_by"], "owner@example.com")

            # 2. Edit rule -> increments rule version to 2
            edit_payload = dict(created_rule)
            edit_payload["kwargs"] = {"min_value": 1, "max_value": 1200}
            upd_res = self.client.put(
                f"/api/tables/databricks/{table}/rules/{rid}",
                params={"connection_id": "workspace-native"},
                json=edit_payload,
            )
            self.assertEqual(upd_res.status_code, 200, upd_res.text)
            self.assertEqual(upd_res.json()["rule"]["version"], 2)
            self.assertEqual(upd_res.json()["rule"]["kwargs"]["max_value"], 1200)

            # 3. Lifecycle transition DRAFT -> ACTIVE (bumps version to 3, ensures enabled=True)
            lc_active = self.client.patch(
                f"/api/tables/databricks/{table}/rules/{rid}/lifecycle",
                params={"connection_id": "workspace-native"},
                json={"lifecycle_status": "ACTIVE"},
            )
            self.assertEqual(lc_active.status_code, 200, lc_active.text)
            self.assertEqual(lc_active.json()["lifecycle_status"], "ACTIVE")
            self.assertEqual(lc_active.json()["version"], 3)
            self.assertTrue(lc_active.json()["rule"]["enabled"])

            # 4. Toggle disabled (bumps version to 4) & deprecate (bumps version to 5)
            tog_res = self.client.patch(
                f"/api/tables/databricks/{table}/rules/{rid}/toggle",
                params={"connection_id": "workspace-native"},
                json={"enabled": False},
            )
            self.assertEqual(tog_res.status_code, 200, tog_res.text)
            self.assertEqual(tog_res.json()["version"], 4)

            lc_dep = self.client.patch(
                f"/api/tables/databricks/{table}/rules/{rid}/lifecycle",
                params={"connection_id": "workspace-native"},
                json={"lifecycle_status": "DEPRECATED"},
            )
            self.assertEqual(lc_dep.status_code, 200, lc_dep.text)
            self.assertEqual(lc_dep.json()["version"], 5)
            self.assertFalse(lc_dep.json()["rule"]["enabled"])

            # 5. Non-owner USER is blocked from mutating/changing lifecycle of another user's rule
            self.active_user = _make_user("other@example.com", UserRole.USER)
            self.assertEqual(
                self.client.patch(
                    f"/api/tables/databricks/{table}/rules/{rid}/lifecycle",
                    params={"connection_id": "workspace-native"},
                    json={"lifecycle_status": "ACTIVE"},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.delete(
                    f"/api/tables/databricks/{table}/rules/{rid}",
                    params={"connection_id": "workspace-native"},
                ).status_code,
                403,
            )
            self.active_user = _make_user("owner@example.com", UserRole.USER)

            # 6. List rules verifies table config version + rule metadata
            lst_res = self.client.get(
                f"/api/tables/databricks/{table}/rules",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(lst_res.status_code, 200)
            self.assertGreaterEqual(lst_res.json()["version"], 5)
            self.assertEqual(lst_res.json()["rules"][0]["lifecycle_status"], "DEPRECATED")

            # 7. Delete rule cleanly
            del_res = self.client.delete(
                f"/api/tables/databricks/{table}/rules/{rid}",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(del_res.status_code, 200)
            after_lst = self.client.get(
                f"/api/tables/databricks/{table}/rules",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(after_lst.status_code, 200)
            self.assertEqual(after_lst.json()["rules"], [])


if __name__ == "__main__":
    unittest.main()
