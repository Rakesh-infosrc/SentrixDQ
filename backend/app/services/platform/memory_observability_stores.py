"""In-memory observability stores for Databricks-only deployment."""

from __future__ import annotations

from typing import Optional

from app.domain.sla_models import SLABreach, SLAConfig, SLAMetrics
from app.domain.slo_models import SLOConfig, SLOStatus
from app.domain.sre_models import SREMetricsRollup


class MemorySlaStore:
    def get_config_for_app(self, app_id: str) -> SLAConfig | None:
        return None

    def log_breach(self, breach: SLABreach) -> None:
        return None

    def list_breaches(self, *, app_id: str) -> list[SLABreach]:
        return []

    def update_metrics(self, metrics: SLAMetrics) -> None:
        return None


class MemorySloStore:
    def get_config(self, app_id: str) -> SLOConfig | None:
        return None

    def upsert_status(self, status: SLOStatus) -> None:
        return None

    def get_status(self, app_id: str, window: str) -> SLOStatus | None:
        return None


class MemorySreMetricsStore:
    def upsert_rollup(self, rollup: SREMetricsRollup) -> None:
        return None

    def get_rollup(self, scope: str, scope_id: Optional[str], window: str) -> SREMetricsRollup | None:
        return None


sla_store = MemorySlaStore()
slo_store = MemorySloStore()
sre_metrics_store = MemorySreMetricsStore()
