"""
Dependency injection entry point for platform providers.

Re-exports ``get_platform_container`` so business code can import from ``app.core.container``
without reaching into provider packages directly.
"""

from __future__ import annotations

from app.platform.factory import get_platform_container
from app.platform.repositories.metadata import (
    AccessRepository,
    AppRepository,
    IncidentRepository,
    TeamRepository,
)
from app.platform.repositories.snapshot import SnapshotRepository
from app.platform.repositories.user import UserRepository

__all__ = [
    "get_platform_container",
    "get_user_repository",
    "get_snapshot_repository",
    "get_app_repository",
    "get_team_repository",
    "get_access_repository",
    "get_incident_repository",
]


def get_user_repository() -> UserRepository:
    """Shared user/session repository for the active platform."""
    return get_platform_container().repositories.users


def get_snapshot_repository() -> SnapshotRepository:
    """Governance snapshot read/write facade (GCP Firestore today)."""
    return get_platform_container().repositories.snapshots


def get_app_repository() -> AppRepository:
    return get_platform_container().repositories.apps


def get_team_repository() -> TeamRepository:
    return get_platform_container().repositories.teams


def get_access_repository() -> AccessRepository:
    return get_platform_container().repositories.access


def get_incident_repository() -> IncidentRepository:
    return get_platform_container().repositories.incidents
