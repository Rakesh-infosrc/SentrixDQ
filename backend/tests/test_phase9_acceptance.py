"""End-to-end Phase 9 acceptance tests (Performance, Caching, Concurrency, Security, Observability, Runbook)."""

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
REPO_ROOT = BACKEND_DIR.parent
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


class Phase9AcceptanceTest(unittest.TestCase):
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
                "JWT_SECRET_KEY": "phase9-test-secret",
            },
            clear=False,
        )
        self.env_patch.start()
        get_settings.cache_clear()
        get_databricks_settings.cache_clear()

        from app.services.cache.metadata import get_metadata_cache_service

        get_metadata_cache_service().clear_all()
        self.super_admin = _make_user("super-admin", UserRole.SUPER_ADMIN)
        self.standard_user = _make_user("analyst", UserRole.USER)
        self.active_user = self.super_admin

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

    def test_security_headers_404_api_routes_and_log_redaction(self) -> None:
        # 1. Unknown API routes must return 404 (not 200 SPA fallback)
        r404 = self.client.get("/api/nonexistent/route")
        self.assertEqual(r404.status_code, 404)
        self.assertEqual(r404.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r404.headers.get("x-frame-options"), "SAMEORIGIN")
        self.assertEqual(r404.headers.get("cache-control"), "no-store")
        self.assertTrue(r404.headers.get("x-correlation-id"))

        # 2. Sensitive query parameters must be redacted in /api/admin/api-calls
        self.client.get("/health?token=supersecret123&safe=ok&api_key=key999")
        calls_res = self.client.get("/api/admin/api-calls?limit=10")
        self.assertEqual(calls_res.status_code, 200, calls_res.text)
        health_calls = [c for c in calls_res.json()["calls"] if c["path"] == "/health"]
        self.assertTrue(health_calls)
        qp = health_calls[-1]["query_params"]
        self.assertNotIn("supersecret123", qp)
        self.assertNotIn("key999", qp)
        self.assertIn("safe=ok", qp)
        self.assertIn("token=***", qp)

    def test_execution_concurrency_limit_and_recovery(self) -> None:
        from app.services.execution.concurrency_control import (
            ConcurrencyLimitExceeded,
            ExecutionConcurrencyController,
        )

        ctrl = ExecutionConcurrencyController(
            max_concurrent=2,
            max_per_table=1,
            acquire_timeout_sec=0.05,
        )

        # Saturate per-table limit cleanly and verify slot release on exception recovery
        with ctrl.execution_slot("databricks", "wbd_catalog.wbd_schema.billing"):
            with self.assertRaises(ConcurrencyLimitExceeded) as ctx:
                with ctrl.execution_slot("databricks", "wbd_catalog.wbd_schema.billing"):
                    pass
            self.assertEqual(ctx.exception.scope, "table")

        # Verify slot released after exception inside execution_slot
        with self.assertRaises(RuntimeError):
            with ctrl.execution_slot("databricks", "wbd_catalog.wbd_schema.billing"):
                raise RuntimeError("simulated warehouse failure")

        stats = ctrl.stats()
        self.assertEqual(stats["active_executions"], 0)
        self.assertEqual(stats["active_tables"], {})
        self.assertEqual(stats["total_accepted"], 2)
        self.assertEqual(stats["total_rejected"], 1)
        self.assertEqual(stats["total_completed"], 1)
        self.assertEqual(stats["total_failed"], 1)

        # Endpoint integration: ConcurrencyLimitExceeded maps to HTTP 429 + Retry-After
        with patch("app.api.routes_results.get_concurrency_controller") as ctrl_mock:
            cm = ctrl_mock.return_value
            cm.execution_slot.side_effect = ConcurrencyLimitExceeded(
                "Busy", scope="global", retry_after_seconds=5
            )
            res = self.client.post(
                "/api/execute/table",
                json={
                    "datasource": "databricks",
                    "table_name": "wbd_catalog.wbd_schema.billing",
                    "connection_id": "workspace-native",
                    "run_mode": "manual",
                },
            )
            self.assertEqual(res.status_code, 429)
            self.assertEqual(res.headers.get("retry-after"), "5")

    def test_ops_status_cache_invalidation_and_runbook(self) -> None:
        from app.services.cache.metadata import get_metadata_cache_service

        cache = get_metadata_cache_service()
        cache.get_or_load("test_ns:item1", namespace="rules", loader=lambda: {"v": 1})
        cache.get_or_load("test_ns:item1", namespace="rules", loader=lambda: {"v": 1})

        with patch("app.providers.databricks.lakebase.healthcheck", return_value={"status": "unconfigured", "branch": "production"}):
            ops_res = self.client.get("/api/admin/ops/status")
            self.assertEqual(ops_res.status_code, 200, ops_res.text)
            body = ops_res.json()
            self.assertIn("metadata_cache", body)
            self.assertIn("concurrency", body)
            self.assertEqual(body["lakebase"]["branch"], "production")
            self.assertGreaterEqual(body["metadata_cache"]["hits"], 1)

        inv_res = self.client.post("/api/admin/cache/invalidate?prefix=test_ns:")
        self.assertEqual(inv_res.status_code, 200, inv_res.text)
        self.assertGreaterEqual(inv_res.json()["entries_removed"], 1)

        # Non-super-admin must receive 403 on ops & cache invalidation
        self.active_user = self.standard_user
        self.assertEqual(self.client.get("/api/admin/ops/status").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/cache/invalidate").status_code, 403)

        # Runbook & deployment files exist without leaking credentials
        runbook = REPO_ROOT / "docs" / "DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md"
        app_yaml = REPO_ROOT / "deployment" / "local-app" / "app.yaml"
        self.assertTrue(runbook.is_file())
        self.assertTrue(app_yaml.is_file())
        app_yaml_text = app_yaml.read_text(encoding="utf-8")
        self.assertIn("sentrixdq-control", app_yaml_text)
        self.assertNotIn("DATABRICKS_TOKEN", app_yaml_text)
        self.assertNotIn("ENCRYPTION_KEY", app_yaml_text)

        # Volume store resolves workspace identity token cleanly in PROD
        from app.providers.databricks.volume_store_adapter import DatabricksVolumeStoreAdapter

        with patch.dict(os.environ, {"DATABRICKS_TOKEN": ""}, clear=False):
            get_databricks_settings.cache_clear()
            adapter = DatabricksVolumeStoreAdapter()
            with patch(
                "app.services.databricks.workspace_identity.get_service_principal_token",
                return_value="sp-obo-token",
            ):
                hdrs = adapter._headers()
                self.assertEqual(hdrs["Authorization"], "Bearer sp-obo-token")


if __name__ == "__main__":
    unittest.main()
