import uuid
import logging
from datetime import datetime, timezone
from typing import Optional, List
from app.domain.sla_models import SLATargetType, SLABreach, SLAConfig, SLAMetrics
from app.domain.incident_models import Incident, IncidentStatus
from app.services.platform.memory_observability_stores import sla_store

logger = logging.getLogger(__name__)

class SLAEngine:
    @staticmethod
    def check_incident_sla(incident: Incident):
        """
        Calculates TTD and TTR for an incident and logs breaches if necessary.
        """
        if not incident.app_id:
            return

        config = sla_store.get_config_for_app(incident.app_id)
        if not config or not config.is_active:
            return

        # 1. Check TTD (Time to Detect)
        # Assuming created_at is the time the incident was logged by the system.
        # Ideally, we compare with the time the data quality first failed in BQ.
        # For v1, we focus on TTR.

        # 2. Check TTR (Time to Resolve)
        if incident.status == IncidentStatus.RESOLVED and incident.resolved_at:
            duration = incident.resolved_at - incident.created_at
            duration_minutes = duration.total_seconds() / 60

            ttr_target = next((t for t in config.targets if t.target_type == SLATargetType.TTR), None)
            if ttr_target and ttr_target.threshold_minutes:
                if duration_minutes > ttr_target.threshold_minutes:
                    SLAEngine.log_breach(
                        incident=incident,
                        target_type=SLATargetType.TTR,
                        actual=duration_minutes,
                        threshold=ttr_target.threshold_minutes,
                        sla_id=config.sla_id
                    )

        SLAEngine.recompute_metrics(incident.app_id)

    @staticmethod
    def log_breach(incident: Incident, target_type: SLATargetType, actual: float, threshold: float, sla_id: str):
        breach_id = f"brc_{uuid.uuid4().hex[:8]}"
        breach = SLABreach(
            breach_id=breach_id,
            sla_id=sla_id,
            app_id=incident.app_id,
            incident_id=incident.incident_id,
            target_type=target_type,
            actual_value=actual,
            threshold_value=threshold,
            detected_at=datetime.now(timezone.utc)
        )
        sla_store.log_breach(breach)
        logger.warning(f"SLA Breach detected for App {incident.app_id}: {target_type} {actual} > {threshold}")

    @staticmethod
    def recompute_metrics(app_id: str):
        """
        Aggregates recent incidents and breaches to update application SLA metrics.
        """
        from app.services.incident_service_v2 import incident_service_v2
        incidents = incident_service_v2.list_incidents(app_id=app_id)
        
        resolved = [i for i in incidents if i.status == IncidentStatus.RESOLVED and i.resolved_at]
        if not resolved:
            return

        total_ttr = sum((i.resolved_at - i.created_at).total_seconds() for i in resolved) / 60
        avg_ttr = total_ttr / len(resolved)

        breaches = sla_store.list_breaches(app_id=app_id)
        
        metrics = SLAMetrics(
            app_id=app_id,
            avg_ttr_minutes=avg_ttr,
            breach_count_last_30d=len(breaches), # simplify for v1
            last_updated=datetime.now(timezone.utc)
        )
        sla_store.update_metrics(metrics)

sla_engine = SLAEngine()
