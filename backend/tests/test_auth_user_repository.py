"""Wave 2B — auth dependency smoke tests (no Firestore required)."""

from __future__ import annotations

import inspect

import pytest


def test_get_user_repository_returns_cached_container_instance():
    from app.core.container import get_user_repository
    from app.platform.factory import get_platform_container

    a = get_user_repository()
    b = get_user_repository()
    assert a is b
    assert a is get_platform_container().repositories.users


def test_user_repository_exposes_auth_session_api():
    from app.core.container import get_user_repository

    repo = get_user_repository()
    required = (
        "get_user_by_username",
        "create_session",
        "get_session",
        "update_session_activity",
        "delete_session",
        "list_users",
        "create_user",
        "update_user",
        "delete_user",
        "log_activity",
        "seed_admin",
        "get_user_raw_by_id",
    )
    for name in required:
        assert hasattr(repo, name), f"missing {name}"
        assert callable(getattr(repo, name))


def test_dependencies_module_uses_user_repository_not_firestore_store():
    from app.core import dependencies

    source = inspect.getsource(dependencies)
    assert "FirestoreUsersStore" not in source
    assert "get_user_repository" in source


def test_routes_auth_uses_user_repository():
    from app.api import routes_auth

    source = inspect.getsource(routes_auth)
    assert "FirestoreUsersStore" not in source
    assert "get_user_repository" in source


def test_audit_service_uses_user_repository():
    from app.services import audit_service

    source = inspect.getsource(audit_service)
    assert "FirestoreUsersStore" not in source
    assert "get_user_repository" in source
