from dataclasses import dataclass

from app.platform.repositories.metadata import (
    AccessRepository,
    AppRepository,
    IncidentRepository,
    TeamRepository,
)
from app.platform.repositories.snapshot import SnapshotRepository
from app.platform.repositories.user import UserRepository


@dataclass(frozen=True)
class RepositoryBundle:
    """Grouped metadata repositories exposed by PlatformContainer."""

    users: UserRepository
    snapshots: SnapshotRepository
    apps: AppRepository
    teams: TeamRepository
    access: AccessRepository
    incidents: IncidentRepository


__all__ = [
    "RepositoryBundle",
    "SnapshotRepository",
    "UserRepository",
    "AppRepository",
    "TeamRepository",
    "AccessRepository",
    "IncidentRepository",
]
