"""End-to-end Phase 1 & Phase 2 acceptance tests (Connection Management & Unity Catalog Discovery)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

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


class Phase1And2AcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        from cryptography.fernet import Fernet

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
            sa.CREDENTIALS_BOOTSTRAP_PATH,
        )
        cps.CONNECTIONS_BOOTSTRAP_PATH = tmp / "databricks_connections.json"
        cps.CREDENTIALS_BOOTSTRAP_PATH = tmp / "databricks_credentials.json.enc"
        sa.CREDENTIALS_BOOTSTRAP_PATH = tmp / "databricks_credentials.json.enc"
        cps._ALL_CONNS_CACHE = None
        cps._ALL_CONNS_CACHE_TS = 0.0
        sa._RUNTIME_SECRETS.clear()
        sa._VAULT_FERNET_CACHE.clear()
        wcs._WORKSPACE_ENSURED_DOC = None
        wcs._WORKSPACE_NATIVE_DISMISSED = False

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

    # ------------------------------------------------------------------
    # Phase 1: Connection Management
    # ------------------------------------------------------------------
    def test_phase1_workspace_identity_and_manual_connection_lifecycle(self) -> None:
        with (
            patch(
                "app.services.databricks.workspace_connection_service.list_unity_catalogs",
                return_value=["dq_bootstrap", "wbd_catalog", "shopsphere_dev"],
            ),
            patch(
                "app.providers.databricks.control_plane_store.write_scope_delta",
                return_value=True,
            ),
            patch(
                "app.services.databricks.workspace_identity.resolve_workspace_user_identity",
                return_value={
                    "username": "owner@example.com",
                    "email": "owner@example.com",
                    "name": "Owner User",
                },
            ),
        ):
            cfg = self.client.get("/api/workspace/config")
            self.assertEqual(cfg.status_code, 200)
            cfg_body = cfg.json()
            self.assertTrue(cfg_body["native"])
            self.assertEqual(cfg_body["connection_id"], "workspace-native")
            self.assertEqual(cfg_body["user_hint"]["email"], "owner@example.com")

            ctx = self.client.get("/api/workspace/context")
            self.assertEqual(ctx.status_code, 200)
            self.assertIn("wbd_catalog", ctx.json()["unity_catalogs"])

        # Create a DEV manual Databricks connection (also tests non-PROD environment handling)
        create_res = self.client.post(
            "/api/integrations/databricks/connections",
            json={
                "connection_name": "Manual UC Dev",
                "environment": "DEV",
                "description": "Phase 1 test connection",
                "owner_team": "data-eng",
            },
        )
        self.assertEqual(create_res.status_code, 200)
        conn = create_res.json()
        cid = conn["id"]
        self.assertEqual(conn["created_by"], "owner@example.com")

        # Duplicate name gets disambiguated cleanly
        dup_res = self.client.post(
            "/api/integrations/databricks/connections",
            json={"connection_name": "Manual UC Dev", "environment": "DEV"},
        )
        self.assertEqual(dup_res.status_code, 200)
        dup_id = dup_res.json()["id"]
        self.assertEqual(dup_res.json()["connection_name"], "Manual UC Dev (2)")

        # Save credentials -> under PROD+databricks local_secrets_allowed() is False,
        # so _save_platform_secret encrypts with Fernet (gAAAAA...) and executes INSERT (never plaintext).
        secret_token = "dapi-super-secret-token-value-123"
        sql_calls: list[tuple[str, tuple]] = []
        mock_sql_client = MagicMock()
        mock_sql_client.execute.side_effect = lambda sql, params=(): sql_calls.append((sql, params))
        with (
            patch(
                "app.providers.databricks.secrets_adapter.platform_catalog",
                return_value="dq_bootstrap",
            ),
            patch(
                "app.providers.databricks.secrets_adapter.platform_sql_client",
                return_value=mock_sql_client,
            ),
            patch(
                "app.providers.databricks.secrets_adapter.ensure_control_config_schema",
                return_value=None,
            ),
        ):
            cred_res = self.client.post(
                f"/api/integrations/databricks/connections/{cid}/credentials",
                json={
                    "payload": {
                        "host": "https://adb-manual.cloud.databricks.com",
                        "http_path": "/sql/1.0/warehouses/wh1",
                        "token": secret_token,
                    }
                },
            )
        self.assertEqual(cred_res.status_code, 200)
        self.assertNotIn(secret_token, cred_res.text)
        insert_calls = [p for sql, p in sql_calls if "INSERT INTO" in sql.upper()]
        self.assertEqual(len(insert_calls), 1)
        import json as _json

        encrypted_doc = _json.loads(insert_calls[0][-1])
        self.assertEqual(encrypted_doc.get("secret_type"), "fernet")
        self.assertTrue(str(encrypted_doc.get("encrypted_payload", "")).startswith("gAAAAA"))
        self.assertNotIn(secret_token, str(encrypted_doc))

        # Verify DEV local encrypted bootstrap storage also encrypts with Fernet
        import app.providers.databricks.control_plane_store as cps
        import app.providers.databricks.secrets_adapter as sa

        with patch.dict(os.environ, {"ENVIRONMENT": "DEV", "USE_LOCAL_SECRETS": "true"}):
            get_settings.cache_clear()
            cps.bootstrap_save_credentials(
                "databricks",
                cid,
                {
                    "host": "https://adb-manual.cloud.databricks.com",
                    "http_path": "/sql/1.0/warehouses/wh1",
                    "token": secret_token,
                },
            )
            enc_text = sa.CREDENTIALS_BOOTSTRAP_PATH.read_text(encoding="utf-8")
            self.assertNotIn(secret_token, enc_text)
            roundtrip = cps.bootstrap_load_credentials("databricks", cid)
            self.assertIsNotNone(roundtrip)
            self.assertEqual(roundtrip["token"], secret_token)
        get_settings.cache_clear()

        # GET connection returns metadata only, never credentials
        get_res = self.client.get(f"/api/integrations/databricks/connections/{cid}")
        self.assertEqual(get_res.status_code, 200)
        self.assertNotIn(secret_token, get_res.text)

        # Non-owner USER is forbidden (ownership/RBAC boundary)
        self.active_user = _make_user("other@example.com", UserRole.USER)
        self.assertEqual(
            self.client.get(f"/api/integrations/databricks/connections/{cid}").status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/integrations/databricks/connections/{cid}").status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/integrations/databricks/connections/{cid}/activate").status_code,
            403,
        )

        # SUPER_ADMIN can manage/inspect; restore owner for rest of lifecycle
        self.active_user = _make_user("admin@example.com", UserRole.SUPER_ADMIN)
        self.assertEqual(
            self.client.get(f"/api/integrations/databricks/connections/{cid}").status_code,
            200,
        )
        self.active_user = _make_user("owner@example.com", UserRole.USER)

        # Test connection (mocked connector + skip slow Delta DDL)
        with (
            patch(
                "app.api.routes_integrations_connections._test_connection",
                return_value={"status": "success", "message": "Connected", "latency_ms": 18.5},
            ),
            patch(
                "app.api.routes_integrations_connections._provision_databricks_connection",
                side_effect=lambda ds, conn_id, payload, result: {
                    **result,
                    "provisioning_status": "ready",
                    "catalog_name": f"dq_data_{conn_id[:8]}",
                },
            ),
        ):
            test_res = self.client.post(f"/api/integrations/databricks/connections/{cid}/test")
            self.assertEqual(test_res.status_code, 200)
            self.assertEqual(test_res.json()["status"], "success")

        # Activate DEV connection -> DEV is active while PROD keeps workspace-native active
        act_res = self.client.post(f"/api/integrations/databricks/connections/{cid}/activate")
        self.assertEqual(act_res.status_code, 200)
        self.assertTrue(act_res.json()["is_active"])

        active_info = self.client.get("/api/integrations/databricks/active-connection").json()
        self.assertEqual(active_info["active_connection_id"], "workspace-native")

        deact_res = self.client.post(f"/api/integrations/databricks/connections/{cid}/deactivate")
        self.assertEqual(deact_res.status_code, 200)
        self.assertFalse(deact_res.json()["is_active"])

        # Create & activate a PROD manual connection -> active-connection switches to it
        prod_res = self.client.post(
            "/api/integrations/databricks/connections",
            json={"connection_name": "Manual UC Prod", "environment": "PROD"},
        )
        self.assertEqual(prod_res.status_code, 200)
        prod_cid = prod_res.json()["id"]
        prod_act = self.client.post(f"/api/integrations/databricks/connections/{prod_cid}/activate")
        self.assertEqual(prod_act.status_code, 200)
        self.assertTrue(prod_act.json()["is_active"])
        self.assertEqual(
            self.client.get("/api/integrations/databricks/active-connection").json()["active_connection_id"],
            prod_cid,
        )
        self.assertEqual(
            self.client.post(f"/api/integrations/databricks/connections/{prod_cid}/deactivate").status_code,
            200,
        )
        self.assertEqual(
            self.client.post("/api/integrations/databricks/connections/workspace-native/activate").status_code,
            200,
        )

        # Delete manual connections cleanly
        self.assertEqual(
            self.client.delete(f"/api/integrations/databricks/connections/{cid}").status_code,
            200,
        )
        self.assertEqual(
            self.client.delete(f"/api/integrations/databricks/connections/{dup_id}").status_code,
            200,
        )
        self.assertEqual(
            self.client.delete(f"/api/integrations/databricks/connections/{prod_cid}").status_code,
            200,
        )

    # ------------------------------------------------------------------
    # Phase 1 Safeguard: Existing catalog skips CREATE CATALOG
    # ------------------------------------------------------------------
    def test_phase1_provisioner_skips_create_catalog_when_catalog_exists(self) -> None:
        from app.providers.databricks.ddl import clear_ddl_ensure_cache
        from app.providers.databricks.provisioner import DatabricksProvisioner

        clear_ddl_ensure_cache()
        executed: list[str] = []
        mock_cur = MagicMock()

        def _exec(stmt: str) -> None:
            executed.append(stmt)

        mock_cur.execute.side_effect = _exec
        mock_cur.fetchall.return_value = [("dq_bootstrap",)]
        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        mock_client = MagicMock()
        mock_client.connect.return_value.__enter__.return_value = mock_conn
        mock_client.execute.side_effect = _exec

        res = DatabricksProvisioner(client=mock_client).provision_catalog("dq_bootstrap")
        self.assertEqual(res.catalog, "dq_bootstrap")
        self.assertFalse(any("CREATE CATALOG" in s.upper() for s in executed))
        self.assertTrue(any("CREATE SCHEMA IF NOT EXISTS" in s.upper() for s in executed))
        self.assertTrue(any("catalog`.`assets`" in s or "CATALOG.ASSETS" in s.upper() for s in executed))
        self.assertTrue(
            any("catalog`.`discovery_runs`" in s or "CATALOG.DISCOVERY_RUNS" in s.upper() for s in executed)
        )

        # Ensure non-product tables (e.g. catalog.columns) are NOT falsely marked ensured
        from app.providers.databricks.ddl import _TABLE_ENSURED, ensure_table

        self.assertIn(("dq_bootstrap", "catalog", "discovery_runs"), _TABLE_ENSURED)
        self.assertNotIn(("dq_bootstrap", "catalog", "columns"), _TABLE_ENSURED)
        executed.clear()
        ensure_table(mock_client, "dq_bootstrap", "catalog", "columns")
        self.assertTrue(any("columns" in s.lower() for s in executed))

    # ------------------------------------------------------------------
    # Phase 2: Unity Catalog Discovery, Views, Scope & Column Metadata
    # ------------------------------------------------------------------
    def test_phase2_discovery_sql_fallback_views_scope_and_columns(self) -> None:
        from app.api.routes_integrations_connections import _clear_cached_discovery_list
        from app.services.integrations.databricks import normalize_databricks_payload

        _clear_cached_discovery_list("databricks", "workspace-native")

        # Create workspace-native connection record
        with (
            patch(
                "app.services.databricks.workspace_connection_service.list_unity_catalogs",
                return_value=["dq_bootstrap", "wbd_catalog"],
            ),
            patch(
                "app.providers.databricks.control_plane_store.write_scope_delta",
                return_value=True,
            ),
        ):
            self.client.get("/api/workspace/config")

        # Mock UC REST returning 403 (simulating OBO sql-only token) so SQL fallbacks execute
        mock_resp_403 = MagicMock(status_code=403, text="Missing scope")

        class _FakeCursor:
            def __init__(self, fail_info_schema: bool = False) -> None:
                self.sql = ""
                self.description = [("catalog",)]
                self.fail_info_schema = fail_info_schema

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql_str: str, params=None):
                self.sql = sql_str
                if self.fail_info_schema and "INFORMATION_SCHEMA.TABLES" in sql_str.upper():
                    raise RuntimeError("information_schema unavailable")

            def fetchall(self):
                s = self.sql.upper()
                if "SHOW CATALOGS" in s:
                    self.description = [("catalog",)]
                    return [("wbd_catalog",), ("dq_bootstrap",)]
                if "SHOW SCHEMAS" in s:
                    self.description = [("databaseName",)]
                    return [("wbd_schema",), ("default",)]
                if "INFORMATION_SCHEMA.TABLES" in s:
                    self.description = [
                        ("table_catalog",),
                        ("table_schema",),
                        ("table_name",),
                        ("table_type",),
                    ]
                    return [
                        ("wbd_catalog", "wbd_schema", "billing", "MANAGED"),
                        ("wbd_catalog", "wbd_schema", "billing_vw", "VIEW"),
                    ]
                if "SHOW TABLES" in s:
                    self.description = [
                        ("database",),
                        ("tableName",),
                        ("isTemporary",),
                    ]
                    return [("wbd_schema", "legacy_tbl", False)]
                if "DESCRIBE TABLE" in s:
                    return [("id", "bigint", ""), ("amount", "double", "")]
                return []

        class _FakeSqlConn:
            def __init__(self, fail_info_schema: bool = False) -> None:
                self.fail_info_schema = fail_info_schema

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def cursor(self):
                return _FakeCursor(fail_info_schema=self.fail_info_schema)

        with (
            patch(
                "app.providers.databricks.secrets_adapter.DatabricksSecretsAdapter.load_secret",
                return_value=normalize_databricks_payload(
                    {
                        "host": "adb-phase-test.cloud.databricks.com",
                        "http_path": "/sql/1.0/warehouses/test123",
                        "token": "dapi-obo-user-token",
                    }
                ),
            ),
            patch("requests.get", return_value=mock_resp_403),
            patch("databricks.sql.connect", return_value=_FakeSqlConn()),
        ):
            dbs_res = self.client.get("/api/integrations/databricks/connections/workspace-native/databases")
            self.assertEqual(dbs_res.status_code, 200)
            self.assertEqual(dbs_res.json()["databases"], ["dq_bootstrap", "wbd_catalog"])

            sch_res = self.client.get(
                "/api/integrations/databricks/connections/workspace-native/schemas",
                params={"database": "wbd_catalog"},
            )
            self.assertEqual(sch_res.status_code, 200)
            self.assertEqual(sch_res.json()["schemas"], ["default", "wbd_schema"])

            tbl_res = self.client.get(
                "/api/integrations/databricks/connections/workspace-native/tables",
                params={"database": "wbd_catalog", "schema": "wbd_schema"},
            )
            self.assertEqual(tbl_res.status_code, 200)
            tbl_body = tbl_res.json()
            self.assertEqual(tbl_body["tables"], ["billing", "billing_vw"])
            types_by_name = {i["name"]: i["table_type"] for i in tbl_body["items"]}
            self.assertEqual(types_by_name["billing"], "MANAGED")
            self.assertEqual(types_by_name["billing_vw"], "VIEW")

            # Also verify SHOW TABLES fallback if information_schema raises
            from app.services import databricks_api as dbx_api
            from app.services.cache.metadata import get_metadata_cache_service

            _clear_cached_discovery_list("databricks", "workspace-native")
            get_metadata_cache_service().invalidate_prefix("discovery:")
            dbx_api._cache.clear()
            with patch("databricks.sql.connect", return_value=_FakeSqlConn(fail_info_schema=True)):
                show_tbl_res = self.client.get(
                    "/api/integrations/databricks/connections/workspace-native/tables",
                    params={"database": "wbd_catalog", "schema": "wbd_schema"},
                )
                self.assertEqual(show_tbl_res.status_code, 200)
                self.assertEqual(show_tbl_res.json()["tables"], ["legacy_tbl"])

            # Verify OBO per-user cache isolation across different user identities & tokens
            from app.api.routes_integrations_connections import _discovery_user_scope

            self.assertNotEqual(
                _discovery_user_scope("workspace-native", _make_user("usera@example.com", UserRole.USER)),
                _discovery_user_scope("workspace-native", _make_user("userb@example.com", UserRole.USER)),
            )
            self.assertNotEqual(
                dbx_api._token_cache_scope("user-token-A"),
                dbx_api._token_cache_scope("user-token-B"),
            )

            # Column metadata + data types (DESCRIBE TABLE SQL fallback)
            col_res = self.client.get(
                "/api/tables/databricks/wbd_catalog.wbd_schema.billing/columns",
                params={"connection_id": "workspace-native"},
            )
            self.assertEqual(col_res.status_code, 200)
            col_body = col_res.json()
            self.assertEqual(col_body["columns"], ["id", "amount"])
            self.assertEqual(
                {c["name"]: c["type"] for c in col_body["columns_details"]},
                {"id": "bigint", "amount": "double"},
            )

        # Connection scope roundtrip (real connections_store save_scope + read_scope_delta),
        # metadata refresh & visible-tables filtering
        saved_scopes: dict[str, dict] = {}

        def _fake_write_scope(cid_arg: str, catalog_arg: str, scope_arg: dict) -> bool:
            saved_scopes[cid_arg] = dict(scope_arg)
            return True

        with (
            patch(
                "app.providers.databricks.control_plane_store.write_scope_delta",
                side_effect=_fake_write_scope,
            ),
            patch(
                "app.providers.databricks.legacy.connections_store.write_scope_delta",
                side_effect=_fake_write_scope,
            ),
            patch(
                "app.providers.databricks.legacy.connections_store.read_scope_delta",
                side_effect=lambda cid_arg, catalog_arg: saved_scopes.get(cid_arg),
            ),
        ):
            scope_put = self.client.put(
                "/api/integrations/databricks/connections/workspace-native/scope",
                json={"scope_enabled": True, "allowed_databases": ["wbd_catalog"]},
            )
            self.assertEqual(scope_put.status_code, 200)
            self.assertEqual(scope_put.json()["allowed_databases"], ["wbd_catalog"])

            scoped_assets = [
                {
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "catalog": "wbd_catalog",
                    "schema": "wbd_schema",
                    "name": "billing",
                    "table_type": "MANAGED",
                }
            ]
            # Verify connection scope filter excludes out-of-scope catalogs
            from app.services.catalog.connection_scope_filter import (
                filter_discovered_tables_by_connection_scope,
            )

            unfiltered_assets = scoped_assets + [
                {
                    "table_name": "other_catalog.priv.secret_tbl",
                    "catalog": "other_catalog",
                    "schema": "priv",
                    "name": "secret_tbl",
                    "table_type": "MANAGED",
                }
            ]
            filtered = filter_discovered_tables_by_connection_scope(
                unfiltered_assets,
                {"scope_enabled": True, "allowed_databases": ["wbd_catalog"]},
            )
            self.assertEqual([t["table_name"] for t in filtered], ["wbd_catalog.wbd_schema.billing"])

            mock_inv_store = MagicMock()
            mock_inv_store.upsert_batch.return_value = 1
            mock_inv_store.tombstone_missing.return_value = 0
            mock_inv_store.get_connection_summary.return_value = {
                "table_count": 1,
                "last_discovered_at": "2026-12-27T00:00:00Z",
            }
            mock_run_store = MagicMock()
            mock_run_store.create_run.return_value = {"scan_run_id": "scan-run-1"}
            with (
                patch(
                    "app.services.catalog.catalog_scanner_service.discover_tables_for_connection",
                    return_value=scoped_assets,
                ),
                patch(
                    "app.services.catalog.catalog_scanner_service.inventory_store",
                    mock_inv_store,
                ),
                patch(
                    "app.services.catalog.catalog_scanner_service.scan_run_store",
                    mock_run_store,
                ),
            ):
                refresh_res = self.client.post(
                    "/api/catalog/connections/workspace-native/refresh",
                    params={"datasource": "databricks", "sync_mode": "true"},
                )
                self.assertEqual(refresh_res.status_code, 200)
                refresh_body = refresh_res.json()
                self.assertEqual(refresh_body["status"], "success")
                self.assertEqual(refresh_body["tables_discovered"], 1)

            with (
                patch(
                    "app.providers.databricks.secrets_adapter.DatabricksSecretsAdapter.load_secret",
                    return_value=normalize_databricks_payload(
                        {
                            "host": "adb-phase-test.cloud.databricks.com",
                            "http_path": "/sql/1.0/warehouses/test123",
                            "token": "dapi-obo-user-token",
                        }
                    ),
                ),
                patch(
                    "app.services.catalog.scoped_discovery_service.discover_tables_for_connection",
                    return_value=scoped_assets,
                ),
            ):
                vis_res = self.client.get(
                    "/api/integrations/databricks/connections/workspace-native/visible-tables"
                )
                self.assertEqual(vis_res.status_code, 200)
                vis_names = [t["table_name"] for t in vis_res.json()["tables"]]
                self.assertEqual(vis_names, ["wbd_catalog.wbd_schema.billing"])


if __name__ == "__main__":
    unittest.main()
