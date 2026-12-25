"""Wave 2D — SnapshotRepository facade smoke tests."""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest


def test_get_snapshot_repository_returns_cached_container_instance():
    from app.core.container import get_snapshot_repository
    from app.platform.factory import get_platform_container

    a = get_snapshot_repository()
    b = get_snapshot_repository()
    assert a is b
    assert a is get_platform_container().repositories.snapshots


def test_snapshot_repository_exposes_governance_api():
    from app.core.container import get_snapshot_repository

    repo = get_snapshot_repository()
    required = (
        "default_lineage_ttl_sec",
        "default_drilldown_ttl_sec",
        "default_column_lineage_ttl_sec",
        "is_lineage_snapshot_fresh",
        "is_drilldown_snapshot_fresh",
        "is_column_lineage_snapshot_fresh",
        "is_upstream_health_snapshot_fresh",
        "read_lineage_snapshot",
        "write_lineage_snapshot",
        "materialize_lineage_snapshot",
        "read_drilldown_snapshot",
        "write_drilldown_snapshot",
        "delete_drilldown_snapshot",
        "materialize_drilldown_snapshot",
        "read_column_lineage_snapshot",
        "write_column_lineage_snapshot",
        "materialize_column_lineage_snapshot",
        "read_upstream_health_snapshot",
        "write_upstream_health_snapshot",
    )
    for name in required:
        assert hasattr(repo, name), f"missing {name}"


@pytest.mark.parametrize(
    "module_path",
    [
        "app.services.dashboard.lineage_snapshot_serving",
        "app.services.dashboard.column_lineage_snapshot_serving",
        "app.services.dashboard.asset_drilldown_serving",
        "app.services.dashboard.snapshot_invalidation",
        "app.services.upstream_table_health",
    ],
)
def test_serving_modules_use_snapshot_repository_not_firestore_store(module_path: str):
    import importlib

    mod = importlib.import_module(module_path)
    source = inspect.getsource(mod)
    assert "firestore_lineage_snapshots_store" not in source
    assert "firestore_asset_drilldown_snapshots_store" not in source
    assert "firestore_column_lineage_snapshots_store" not in source
    assert "firestore_upstream_health_snapshots_store" not in source
    assert "get_snapshot_repository" in source


def test_gcp_snapshot_repository_delegates_lineage_read():
    from app.providers.gcp.snapshot_repository import GcpSnapshotRepository

    repo = GcpSnapshotRepository()
    with patch(
        "app.providers.gcp.snapshot_repository.lineage_table_snapshots_store"
    ) as store:
        store.read_snapshot.return_value = {"payload": {"upstream_table_ids": ["a"]}}
        out = repo.read_lineage_snapshot("bigquery", "conn", "proj.ds.t")
        store.read_snapshot.assert_called_once_with("bigquery", "conn", "proj.ds.t")
        assert out["payload"]["upstream_table_ids"] == ["a"]


def test_gcp_snapshot_repository_freshness_delegates():
    from app.providers.gcp.snapshot_repository import GcpSnapshotRepository

    repo = GcpSnapshotRepository()
    now = datetime.now(timezone.utc).isoformat()
    envelope = {"updated_at": now, "snapshot_ttl_seconds": 600}
    assert repo.is_lineage_snapshot_fresh(envelope, ttl_sec=600) is True
    stale = {
        "updated_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
        "snapshot_ttl_seconds": 600,
    }
    assert repo.is_lineage_snapshot_fresh(stale, ttl_sec=600) is False


def test_materialize_drilldown_delegates_to_gcp_task():
    from app.providers.gcp.snapshot_repository import GcpSnapshotRepository

    repo = GcpSnapshotRepository()
    with patch(
        "app.providers.gcp.snapshot_repository.materialize_asset_drilldown_snapshot_task"
    ) as task:
        repo.materialize_drilldown_snapshot(
            "bq",
            "c1",
            "t1",
            "prod",
            {"x": 1},
            ttl_seconds=300,
        )
        task.assert_called_once()
        args, kwargs = task.call_args
        assert args[:5] == ("bq", "c1", "t1", "prod", {"x": 1})
        assert kwargs["ttl_seconds"] == 300
