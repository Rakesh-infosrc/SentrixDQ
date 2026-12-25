"""Phase 1 — deployment readiness and platform boundary tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.paths import resolve_frontend_dist
from app.main import create_app
from app.services.platform.catalog_stores import get_catalog_inventory_store, get_catalog_scan_run_store
from app.services.platform.readiness import check_readiness


def test_resolve_frontend_dist_prefers_env(monkeypatch, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("FRONTEND_DIST_PATH", str(dist))
    resolve_frontend_dist.cache_clear()
    assert resolve_frontend_dist() == dist
    resolve_frontend_dist.cache_clear()


def test_health_and_ready_endpoints():
    client = TestClient(create_app())
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = client.get("/ready")
    assert ready.status_code in {200, 503}
    body = ready.json()
    assert body["status"] in {"ready", "not_ready", "degraded"}
    assert "checks" in body


def test_readiness_skips_warehouse_without_env(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    monkeypatch.delenv("DATABRICKS_HTTP_PATH", raising=False)
    monkeypatch.delenv("DATABRICKS_TOKEN", raising=False)
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    payload = check_readiness()
    sql_check = next(c for c in payload["checks"] if c["name"] == "sql_warehouse")
    assert sql_check["status"] == "skipped"


def test_catalog_store_factory_routes_databricks(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    from app.core.config import get_settings

    get_settings.cache_clear()
    inv = get_catalog_inventory_store()
    scan = get_catalog_scan_run_store()
    assert inv.__class__.__name__ == "_DatabricksInventoryAdapter"
    assert scan.__class__.__name__ == "_DatabricksScanRunAdapter"


def test_platform_factory_rejects_non_databricks(monkeypatch):
    monkeypatch.setenv("PLATFORM", "gcp")
    from app.core.config import get_settings
    from app.platform.factory import clear_platform_container_cache, get_platform_container

    get_settings.cache_clear()
    clear_platform_container_cache()
    with pytest.raises(RuntimeError, match="Databricks-only"):
        get_platform_container()
    clear_platform_container_cache()


def test_platform_boundary_script_runs():
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "check_platform_boundaries.py")],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
