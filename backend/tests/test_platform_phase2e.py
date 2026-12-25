"""Wave 2E — final business-logic decoupling smoke tests."""

from __future__ import annotations

import inspect

import pytest


@pytest.mark.parametrize(
    "getter,attr",
    [
        ("get_app_repository", "get_app"),
        ("get_team_repository", "list_teams"),
        ("get_access_repository", "list_requests"),
        ("get_incident_repository", "list_incidents"),
    ],
)
def test_metadata_repository_getters(getter: str, attr: str):
    from app.core import container

    fn = getattr(container, getter)
    a = fn()
    b = fn()
    assert a is b
    assert hasattr(a, attr)


def test_snapshot_repository_widget_surface():
    from app.core.container import get_snapshot_repository

    repo = get_snapshot_repository()
    for name in (
        "get_kpi_context_snapshot",
        "materialize_kpi_context_snapshot",
        "stream_lineage_table_snapshots",
        "default_executive_ttl_sec",
        "kpi_connection_scope_key",
    ):
        assert hasattr(repo, name), name


@pytest.mark.parametrize(
    "module_path",
    [
        "app.api.routes_teams",
        "app.api.routes_apps",
        "app.api.routes_access",
        "app.services.incident_service_v2",
        "app.services.rbac_scope_service",
        "app.services.dashboard_lineage_service",
        "app.workers.freshness_evaluator_worker",
    ],
)
def test_migrated_modules_avoid_direct_metadata_stores(module_path: str):
    import importlib

    mod = importlib.import_module(module_path)
    source = inspect.getsource(mod)
    assert "FirestoreUsersStore" not in source
    assert "firestore_apps_store" not in source
    assert "firestore_teams_store" not in source
    assert "firestore_access_store" not in source
    assert "firestore_incidents_v2_store" not in source
    assert "from google.cloud import firestore" not in source


def test_dashboard_lineage_service_uses_lineage_store_facade():
    from app.services import dashboard_lineage_service

    source = inspect.getsource(dashboard_lineage_service)
    assert "get_dashboard_lineage_store" in source
    assert "google.cloud" not in source
