"""Databricks platform container."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.platform.interfaces.ai import AIProvider
from app.platform.interfaces.blob_store import BlobStore
from app.platform.interfaces.queue import QueueProvider
from app.platform.interfaces.secrets import SecretsProvider
from app.platform.repositories import RepositoryBundle
from app.providers.databricks.ai_adapter import DatabricksAIAdapter
from app.providers.databricks.legacy import (
    anomaly_observations_store,
    anomaly_rules_store,
    anomaly_store,
    config_store,
    connections_store,
    results_store,
    rule_results_store,
    schedule_store,
    summary_store,
)
from app.providers.databricks.legacy.dashboard_lineage_store import dashboard_lineage_store
from app.providers.databricks.metadata_repositories import (
    DatabricksAccessRepository,
    DatabricksAppRepository,
    DatabricksIncidentRepository,
    DatabricksTeamRepository,
)
from app.providers.databricks.queue_adapter import DatabricksQueueAdapter
from app.providers.databricks.scheduler_adapter import DatabricksSchedulerAdapter
from app.providers.databricks.secrets_adapter import DatabricksSecretsAdapter
from app.providers.databricks.snapshot_repository import DatabricksSnapshotRepository
from app.providers.databricks.user_repository import DatabricksUserRepository
from app.providers.databricks.volume_store_adapter import DatabricksVolumeStoreAdapter


@dataclass
class DatabricksPlatformContainer:
    queue: QueueProvider
    secrets: SecretsProvider
    blob_store: BlobStore
    ai: AIProvider
    scheduler: DatabricksSchedulerAdapter
    repositories: RepositoryBundle

    @classmethod
    def create(cls) -> "DatabricksPlatformContainer":
        return cls(
            queue=DatabricksQueueAdapter(),
            secrets=DatabricksSecretsAdapter(),
            blob_store=DatabricksVolumeStoreAdapter(),
            ai=DatabricksAIAdapter(),
            scheduler=DatabricksSchedulerAdapter(),
            repositories=RepositoryBundle(
                users=DatabricksUserRepository(),
                snapshots=DatabricksSnapshotRepository(),
                apps=DatabricksAppRepository(),
                teams=DatabricksTeamRepository(),
                access=DatabricksAccessRepository(),
                incidents=DatabricksIncidentRepository(),
            ),
        )

    @property
    def legacy_config_store(self) -> Any:
        return config_store

    @property
    def legacy_summary_store(self) -> Any:
        return summary_store

    @property
    def legacy_results_store(self) -> Any:
        return results_store

    @property
    def legacy_anomaly_rules_store(self) -> Any:
        return anomaly_rules_store

    @property
    def legacy_anomaly_observations_store(self) -> Any:
        return anomaly_observations_store

    @property
    def legacy_schedule_store(self) -> Any:
        return schedule_store

    @property
    def legacy_anomaly_store(self) -> Any:
        return anomaly_store

    @property
    def legacy_rule_results_store(self) -> Any:
        return rule_results_store

    @property
    def legacy_connections_store(self) -> Any:
        return connections_store

    @property
    def legacy_dashboard_lineage_store(self) -> Any:
        return dashboard_lineage_store
