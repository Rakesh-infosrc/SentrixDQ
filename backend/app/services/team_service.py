import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from app.domain.observability_models import Team, TeamMetrics
from app.core.container import get_app_repository, get_incident_repository, get_team_repository
from app.domain.incident_models import IncidentStatus

logger = logging.getLogger(__name__)

class TeamService:
    @staticmethod
    def compute_team_metrics(team_id: str) -> TeamMetrics:
        """
        Ownership + Accountability logic:
        Fetch apps -> calculate avg health
        Fetch incidents -> count active + breached
        """
        try:
            team = get_team_repository().get_team(team_id)
            if not team:
                return TeamMetrics()

            # 1. Fetch Apps owned by this team
            apps = get_app_repository().list_apps(team_id=team_id, connection_id=team.connection_id)
            apps_count = len(apps)
            
            avg_health = 100.0
            if apps_count > 0:
                avg_health = sum(a.health_score for a in apps) / apps_count

            # 2. Fetch Incidents assigned to this team
            team_incidents = get_incident_repository().list_incidents(
                connection_id=team.connection_id,
                team_id=team_id,
                limit=500 # Sufficient for metrics
            )
            
            active_incidents = [
                i for i in team_incidents
                if (i.status.value if hasattr(i.status, "value") else i.status) not in ["RESOLVED", "CLOSED"]
            ]
            active_p1 = [i for i in active_incidents if str(getattr(i, "severity", "")).upper() == "P1"]
            sla_breaches = [
                i for i in team_incidents
                if (getattr(i, "sla_status", "") == "BREACHED")
            ]

            # Avg MTTR from resolved incidents (minutes)
            resolved = [i for i in team_incidents if getattr(i, "resolved_at", None)]
            mttr_values: list[float] = []
            for inc in resolved:
                try:
                    created = getattr(inc, "created_at", None)
                    resolved_at = getattr(inc, "resolved_at", None)
                    if not created or not resolved_at:
                        continue
                    mttr_values.append((resolved_at - created).total_seconds() / 60.0)
                except Exception:
                    continue
            avg_mttr = sum(mttr_values) / len(mttr_values) if mttr_values else 0.0

            open_count = len(active_incidents)
            breach_count = len(sla_breaches)
            p1_count = len(active_p1)

            # Workload score: weighted operational pressure + time-to-recover.
            workload_score = float(open_count) + (2.0 * float(p1_count)) + (3.0 * float(breach_count)) + (avg_mttr / 60.0)
            if workload_score >= 40 or breach_count >= 10 or p1_count >= 5:
                workload_state = "OVERLOADED"
            elif workload_score >= 15 or breach_count >= 3 or p1_count >= 2:
                workload_state = "LOADED"
            else:
                workload_state = "HEALTHY"

            return TeamMetrics(
                members_count=len(team.member_ids),
                applications_count=apps_count,
                active_incidents=len(active_incidents),
                sla_breaches=len(sla_breaches),
                health_score=round(avg_health, 2),
                open_incidents=open_count,
                active_p1_count=p1_count,
                avg_mttr_minutes=round(avg_mttr, 2),
                workload_score=round(workload_score, 2),
                workload_state=workload_state,
            )
        except Exception as e:
            logger.error(f"Failed to compute team metrics for {team_id}: {e}")
            return TeamMetrics()

team_service = TeamService()
