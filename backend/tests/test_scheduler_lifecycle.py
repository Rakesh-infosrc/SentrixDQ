"""Schedule API mounting and scheduler lifecycle tests."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.routing import APIRoute


def _route_paths(app) -> set[str]:
    paths: set[str] = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in route.methods or []:
                paths.add(f"{method} {route.path}")
    return paths


def test_schedule_routes_mounted():
    from app.main import create_app

    app = create_app()
    paths = _route_paths(app)

    assert "POST /api/tables/{datasource}/{table_name}/schedule" in paths
    assert "GET /api/tables/{datasource}/{table_name}/schedule" in paths
    assert "DELETE /api/tables/{datasource}/{table_name}/schedule" in paths
    assert "GET /api/scheduler/jobs" in paths
    assert "POST /api/scheduler/trigger/table" in paths


def test_startup_calls_start_scheduler_when_enabled():
    mock_settings = MagicMock()
    mock_settings.enable_background_scheduler = True
    mock_settings.platform = "databricks"
    mock_settings.environment.value = "DEV"
    mock_settings.service_name = "dq-test"
    mock_settings.cors_allow_origins = []

    with patch("app.main.get_settings", return_value=mock_settings):
        with patch("app.services.scheduler.table_scheduler.start_scheduler") as start_mock:
            with patch("app.core.container.get_user_repository") as repo_mock:
                repo_mock.return_value.seed_admin = MagicMock()
                from app.main import create_app

                app = create_app()
                startup_handlers = list(app.router.on_startup)
                assert startup_handlers

                import asyncio

                asyncio.get_event_loop().run_until_complete(startup_handlers[0]())

    start_mock.assert_called_once()


def test_startup_skips_scheduler_when_disabled():
    mock_settings = MagicMock()
    mock_settings.enable_background_scheduler = False
    mock_settings.platform = "databricks"
    mock_settings.environment.value = "DEV"
    mock_settings.service_name = "dq-test"
    mock_settings.cors_allow_origins = []

    with patch("app.main.get_settings", return_value=mock_settings):
        with patch("app.services.scheduler.table_scheduler.start_scheduler") as start_mock:
            with patch("app.core.container.get_user_repository") as repo_mock:
                repo_mock.return_value.seed_admin = MagicMock()
                from app.main import create_app

                app = create_app()
                startup_handlers = list(app.router.on_startup)

                import asyncio

                asyncio.get_event_loop().run_until_complete(startup_handlers[0]())

    start_mock.assert_not_called()


def test_shutdown_calls_stop_scheduler():
    from app.main import create_app

    app = create_app()
    shutdown_handlers = list(app.router.on_shutdown)
    assert shutdown_handlers

    with patch("app.services.scheduler.table_scheduler.stop_scheduler") as stop_mock:
        import asyncio

        asyncio.get_event_loop().run_until_complete(shutdown_handlers[0]())

    stop_mock.assert_called_once()


def test_schedule_crud_uses_delta_store():
    from app.providers.databricks.legacy import schedule_store

    with patch(
        "app.providers.databricks.legacy.schedule_store.write_schedule_delta",
        return_value=True,
    ) as write_delta:
        with patch(
            "app.providers.databricks.legacy.schedule_store._resolve_connection_id",
            return_value="conn-1",
        ):
            saved = schedule_store.save_schedule(
                "databricks",
                "cat.schema.table",
                {"enabled": True, "frequency": "daily", "time": "02:00", "timezone": "UTC"},
            )

    write_delta.assert_called_once()
    assert saved["table_name"] == "cat.schema.table"
    assert saved["enabled"] is True


def test_reload_schedules_reads_from_store():
    from app.services.scheduler import table_scheduler

    table_scheduler._job_ids.clear()
    table_scheduler._scheduler = None

    schedules = [
        {
            "datasource": "databricks",
            "table_name": "cat.schema.table",
            "enabled": True,
            "frequency": "daily",
            "time": "03:00",
            "timezone": "UTC",
        }
    ]

    mock_scheduler = MagicMock()
    mock_scheduler.running = False

    with patch.object(table_scheduler, "get_schedule_store") as store_mock:
        store_mock.return_value.list_schedules.return_value = schedules
        with patch.object(table_scheduler, "get_scheduler", return_value=mock_scheduler):
            table_scheduler.start_scheduler()

    mock_scheduler.start.assert_called_once()
    mock_scheduler.add_job.assert_called_once()
    args, kwargs = mock_scheduler.add_job.call_args
    assert args[0] is table_scheduler._run_scheduled_table_checks
    assert kwargs["args"] == ["databricks", "cat.schema.table"]
