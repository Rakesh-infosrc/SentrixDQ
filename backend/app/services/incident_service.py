from __future__ import annotations
import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

from sqlalchemy import select, insert, update, delete
from app.services.results_store import get_engine, dq_incidents, init_db
from app.domain.incident_models import Incident, IncidentStatus, IncidentCreate, IncidentUpdate

logger = logging.getLogger(__name__)

class IncidentManagementService:
    def __init__(self):
        pass # init_db is now called lazily when needed
        self.engine = get_engine()

    def _utc_now(self) -> datetime:
        return datetime.now(timezone.utc)

    def create_incident(self, request: IncidentCreate, creator: str) -> Incident:
        incident_id = f"INC-{uuid.uuid4().hex[:8].upper()}"
        now = self._utc_now()
        
        values = {
            "incident_id": incident_id,
            "table_name": request.table_name,
            "datasource": request.datasource,
            "connection_id": request.connection_id,
            "execution_id": request.execution_id,
            "rule_id": request.rule_id,
            "status": IncidentStatus.NEW.value,
            "assignee": request.assigned_user,
            "creator": creator,
            "title": request.title,
            "description": request.description,
            "created_at": now,
            "updated_at": now,
            "resolved_at": None,
            "fix_explanation": None
        }
        
        with self.engine.begin() as conn:
            conn.execute(insert(dq_incidents).values(**values))
            
        try:
            from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_snapshot

            invalidate_asset_drilldown_snapshot(
                datasource=request.datasource,
                table_name=request.table_name,
                connection_id=request.connection_id,
                reason="incident_v1_create",
            )
        except Exception:
            logger.debug("asset drilldown invalidate after v1 incident create failed", exc_info=True)

        return Incident(**values)

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(dq_incidents).where(dq_incidents.c.incident_id == incident_id)
            ).mappings().first()
            
            if row:
                return Incident.model_validate(row)
        return None

    def list_incidents(self, 
                       datasource: Optional[str] = None, 
                       table_name: Optional[str] = None,
                       status: Optional[IncidentStatus] = None) -> List[Incident]:
        stmt = select(dq_incidents)
        if datasource:
            stmt = stmt.where(dq_incidents.c.datasource == datasource)
        if table_name:
            stmt = stmt.where(dq_incidents.c.table_name == table_name)
        if status:
            stmt = stmt.where(dq_incidents.c.status == status.value)
            
        stmt = stmt.order_by(dq_incidents.c.created_at.desc())
        
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).mappings().all()
            return [Incident.model_validate(r) for r in rows]

    def update_incident(self, incident_id: str, update_data: IncidentUpdate) -> Optional[Incident]:
        now = self._utc_now()
        values: Dict[str, Any] = {"updated_at": now}
        
        update_dict = update_data.model_dump(exclude_unset=True)
        affect = bool(
            set(update_dict).intersection(
                {"status", "assignee", "title", "description", "fix_explanation", "connection_id", "datasource", "table_name"}
            )
        )
        for k, v in update_dict.items():
            if isinstance(v, IncidentStatus):
                values[k] = v.value
            else:
                values[k] = v
                
        # If status is changing to RESOLVED, sets resolved_at
        if update_data.status == IncidentStatus.RESOLVED:
            values["resolved_at"] = now
            
        with self.engine.begin() as conn:
            conn.execute(
                update(dq_incidents)
                .where(dq_incidents.c.incident_id == incident_id)
                .values(**values)
            )
            
        inv = self.get_incident(incident_id)
        if inv and affect:
            try:
                from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_snapshot

                invalidate_asset_drilldown_snapshot(
                    datasource=inv.datasource,
                    table_name=inv.table_name,
                    connection_id=inv.connection_id,
                    reason="incident_v1_update",
                )
            except Exception:
                logger.debug("asset drilldown invalidate after v1 incident update failed", exc_info=True)

        return inv

    def get_incidents_by_table(self, table_name: str, datasource: str) -> List[Incident]:
        """Convenience method for finding all incidents (active or historical) for a specific asset."""
        return self.list_incidents(datasource=datasource, table_name=table_name)

incident_service = IncidentManagementService()
