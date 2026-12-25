from __future__ import annotations

import logging
import asyncio
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings
from app.core.container import get_app_repository, get_incident_repository
from app.services.platform.store_factory import get_summary_store
from app.services.risk_engine_v2 import risk_engine_v2
from app.domain.observability_models import App, TableRef

logger = logging.getLogger(__name__)


class ApplicationService:
    async def compute_application_health(self, app_id: str, connection_id: str | None = None) -> dict[str, Any] | None:
        app = await asyncio.to_thread(get_app_repository().get_app, app_id)
        if not app:
            logger.warning("Application %s not found for health computation", app_id)
            return None

        if connection_id and app.connection_id != connection_id:
            connection_id = app.connection_id
        else:
            connection_id = app.connection_id

        table_refs = self._normalize_table_refs(app)
        total_tables = len(table_refs)

        if not table_refs:
            updates = {
                "health_score": 100.0,
                "risk_score": 0.0,
                "avg_risk_score": 0.0,
                "incident_count": 0,
                "total_tables_count": 0,
                "monitored_tables_count": 0,
                "updated_at": datetime.now(timezone.utc),
            }
            await asyncio.to_thread(get_app_repository().update_app, app_id, updates)
            return updates

        health_scores: list[float] = []
        risk_scores: list[float] = []
        env = get_settings().environment.value

        for ref in table_refs:
            summary = await self._get_table_summary(env, ref.datasource, ref.table_name, ref.connection_id)
            if summary and summary.get("latest_dq_score") is not None:
                health_scores.append(float(summary["latest_dq_score"]))

            risk_data = await asyncio.to_thread(
                risk_engine_v2.get_asset_risk,
                ref.datasource,
                ref.table_name,
                connection_id=ref.connection_id,
            )
            if risk_data and "risk_score" in risk_data:
                risk_scores.append(float(risk_data["risk_score"]))

        incidents = await asyncio.to_thread(
            get_incident_repository().list_incidents,
            app_id=app_id,
            connection_id=connection_id,
        )
        active_incidents = [
            i
            for i in incidents
            if (i.status.value if hasattr(i.status, "value") else i.status) not in ["RESOLVED", "CLOSED"]
        ]
        incident_count = len(active_incidents)
        monitored_count = len(health_scores)
        avg_health = sum(health_scores) / monitored_count if monitored_count > 0 else 100.0
        max_risk = max(risk_scores) if risk_scores else 0.0
        avg_risk = sum(risk_scores) / len(risk_scores) if risk_scores else 0.0
        weighted_risk = (max_risk * 0.7) + (avg_risk * 0.3)

        updates = {
            "health_score": round(avg_health, 1),
            "risk_score": round(max_risk, 1),
            "avg_risk_score": round(weighted_risk, 1),
            "incident_count": incident_count,
            "total_tables_count": total_tables,
            "monitored_tables_count": monitored_count,
            "updated_at": datetime.now(timezone.utc),
        }
        await asyncio.to_thread(get_app_repository().update_app, app_id, updates)
        return updates

    def _normalize_table_refs(self, app: App) -> list[TableRef]:
        refs: list[TableRef] = []
        for ref in app.table_refs or []:
            if isinstance(ref, TableRef):
                refs.append(ref)
            elif isinstance(ref, dict):
                try:
                    refs.append(TableRef.model_validate(ref))
                except Exception:
                    continue
            elif isinstance(ref, str) and app.connection_id and ":" in ref:
                ds, tn = ref.split(":", 1)
                refs.append(TableRef(connection_id=app.connection_id, datasource=ds, table_name=tn))
        return [r for r in refs if r.connection_id == app.connection_id]

    async def _get_table_summary(
        self,
        env: str,
        datasource: str,
        table_name: str,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            get_summary_store().get_summary,
            env,
            datasource,
            table_name,
            connection_id,
        )

    async def update_all_apps_for_table(self, datasource: str, table_name: str, connection_id: str | None = None):
        ref = f"{datasource}:{table_name}"
        apps = await asyncio.to_thread(get_app_repository().list_apps, connection_id=connection_id)
        impacted_apps = [
            a
            for a in apps
            if any(
                (isinstance(r, TableRef) and r.connection_id == connection_id and f"{r.datasource}:{r.table_name}" == ref)
                or (isinstance(r, dict) and r.get("connection_id") == connection_id and f"{r.get('datasource')}:{r.get('table_name')}" == ref)
                or (isinstance(r, str) and r == ref)
                for r in (a.table_refs or [])
            )
        ]
        for app in impacted_apps:
            await self.compute_application_health(app.app_id, connection_id=connection_id)

    async def get_application_details(self, app_id: str) -> dict[str, Any] | None:
        app = await asyncio.to_thread(get_app_repository().get_app, app_id)
        if not app:
            return None
        health = await self.compute_application_health(app_id, connection_id=app.connection_id)
        return {
            "app": app.model_dump() if hasattr(app, "model_dump") else app,
            "health": health,
        }


application_service = ApplicationService()
