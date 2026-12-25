from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from app.domain.incident_models import SLAStatus
from app.domain.sre_models import SREMetricsRollup
from app.core.container import get_incident_repository
from app.services.platform.memory_observability_stores import sre_metrics_store

logger = logging.getLogger(__name__)


class SREMetricsService:
    def compute_rollup(
        self,
        *,
        scope: str,
        scope_id: Optional[str],
        window: str,
        connection_ids: Optional[list[str]] = None,
        persist: bool = True,
    ) -> SREMetricsRollup:
        # For now we compute from Firestore incidents and reuse the existing time_range filter.
        filters: dict = {"time_range": window, "limit": 500}
        if connection_ids:
            filters["connection_ids"] = connection_ids
        if scope == "team" and scope_id:
            filters["team_id"] = scope_id
        if scope == "app" and scope_id:
            filters["app_id"] = scope_id
        if scope == "connection" and scope_id:
            filters["connection_id"] = scope_id

        incidents = get_incident_repository().list_incidents(**filters)
        count = len(incidents)

        def _avg(values: list[float]) -> float:
            return round(sum(values) / len(values), 2) if values else 0.0

        mtta_vals: list[float] = []
        mttr_vals: list[float] = []
        mttd_vals: list[float] = []

        breached_count = 0
        for inc in incidents:
            try:
                if str(getattr(inc, "sla_status", "")).upper() == SLAStatus.BREACHED.value:
                    breached_count += 1
            except Exception:
                pass

            # Prefer persisted snapshots (minutes) if present.
            for field, bucket in [
                ("mtta_minutes", mtta_vals),
                ("mttr_minutes", mttr_vals),
                ("mttd_minutes", mttd_vals),
            ]:
                v = getattr(inc, field, None)
                if v is None:
                    continue
                try:
                    bucket.append(float(v))
                except Exception:
                    continue

        sla_compliance = 100.0
        if count > 0:
            sla_compliance = round(100.0 * float(count - breached_count) / float(count), 2)

        rollup = SREMetricsRollup(
            scope=scope,
            scope_id=scope_id,
            window=window,
            generated_at=datetime.now(timezone.utc),
            incident_count=count,
            avg_mttd_minutes=_avg(mttd_vals),
            avg_mtta_minutes=_avg(mtta_vals),
            avg_mttr_minutes=_avg(mttr_vals),
            sla_compliance_pct=sla_compliance,
            breached_count=breached_count,
        )
        if persist:
            try:
                sre_metrics_store.upsert_rollup(rollup)
            except Exception as exc:
                logger.warning("Failed to persist SRE rollup: %s", exc)
        return rollup

    def get_rollup(
        self,
        *,
        scope: str,
        scope_id: Optional[str],
        window: str,
        connection_ids: Optional[list[str]] = None,
        force_recompute: bool = False,
    ) -> SREMetricsRollup:
        if not force_recompute:
            cached = sre_metrics_store.get_rollup(scope, scope_id, window)
            if cached:
                return cached
        return self.compute_rollup(scope=scope, scope_id=scope_id, window=window, connection_ids=connection_ids, persist=True)


sre_metrics_service = SREMetricsService()

