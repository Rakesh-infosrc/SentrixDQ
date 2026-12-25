from __future__ import annotations

import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Any

from app.core.config import get_settings
from app.services.dashboard_lineage_service import DashboardLineageService

logger = logging.getLogger(__name__)


class RiskEngineV2:
    def __init__(self):
        self._cache: dict[str, tuple[dict[str, Any], float]] = {}
        self.cache_ttl = 600
        self.lineage_service = DashboardLineageService()

    def get_asset_risk(
        self,
        datasource: str,
        table_name: str,
        connection_id: str | None = None,
        app_id: str | None = None,
    ) -> dict[str, Any]:
        asset_key = f"{connection_id or 'global'}:{datasource}:{table_name}"
        if asset_key in self._cache:
            data, ts = self._cache[asset_key]
            if time.time() - ts < self.cache_ttl:
                return data

        try:
            lineage = self.lineage_service.get_lineage_for_table(table_name)
            dashboards = lineage.get("dashboards", [])
            impact_count = len(dashboards)
            impact_norm = min((impact_count / 10) * 100, 100)

            metrics = self._fetch_run_metrics(datasource, table_name, connection_id=connection_id)
            severity_val = 40
            freq_score = metrics["failure_freq_norm"]
            freshness_score = metrics["freshness_norm"]
            total_risk = (freq_score * 0.3) + (severity_val * 0.2) + (impact_norm * 0.3) + (freshness_score * 0.2)

            result = {
                "risk_score": round(total_risk, 1),
                "risk_delta": round(metrics["risk_delta"], 1),
                "risk_breakdown": {
                    "failure_freq": round(freq_score, 1),
                    "freshness": round(freshness_score, 1),
                    "business_impact": round(impact_norm, 1),
                    "severity": severity_val,
                },
                "trends": metrics["trends"],
                "recovery_rate": metrics["recovery_rate"],
                "last_success_ts": metrics["last_success_ts"],
            }
            self._cache[asset_key] = (result, time.time())
            return result
        except Exception as exc:
            logger.error("Failed to calculate risk for %s: %s", asset_key, exc)
            return self._get_fallback_score()

    def _fetch_run_metrics(
        self,
        datasource: str,
        table_name: str,
        connection_id: str | None = None,
    ) -> dict[str, Any]:
        empty = {
            "failure_freq_norm": 0,
            "freshness_norm": 0,
            "trends": [],
            "recovery_rate": 0,
            "last_success_ts": None,
            "risk_delta": 0,
        }
        try:
            from app.services.platform.store_factory import get_results_store

            settings = get_settings()
            history = get_results_store().read_last_n_days(
                settings.environment.value,
                datasource,
                table_name,
                days=7,
                connection_id=connection_id,
            )
        except Exception as exc:
            logger.warning("Run metrics unavailable for %s: %s", table_name, exc)
            return empty

        if not history:
            return empty

        total_runs = len(history)
        total_fails = sum(1 for row in history if str(row.get("status") or "").upper() in {"FAIL", "ERROR"})
        freq_norm = (total_fails / total_runs) * 100 if total_runs else 0

        last_success = None
        for row in history:
            if str(row.get("status") or "").upper() == "PASS":
                ts_raw = row.get("execution_ts") or row.get("ts")
                if ts_raw:
                    try:
                        last_success = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                        break
                    except Exception:
                        continue

        freshness_norm = 0
        if last_success:
            if last_success.tzinfo is None:
                last_success = last_success.replace(tzinfo=timezone.utc)
            hours = (datetime.now(timezone.utc) - last_success).total_seconds() / 3600
            freshness_norm = min((hours / 48) * 100, 100)
        elif total_runs:
            freshness_norm = 100

        recovery_rate = ((total_runs - total_fails) / total_runs) * 100 if total_runs else 0
        return {
            "failure_freq_norm": freq_norm,
            "freshness_norm": freshness_norm,
            "trends": [],
            "recovery_rate": round(recovery_rate, 1),
            "last_success_ts": last_success.isoformat() if last_success else None,
            "risk_delta": 0,
        }

    def get_historical_sla_metrics(self) -> dict[str, Any]:
        return {"avg_resolution_hours": 0, "breach_rate": 0}

    def _get_fallback_score(self) -> dict[str, Any]:
        return {
            "risk_score": 0,
            "risk_delta": 0,
            "risk_breakdown": {"failure_freq": 0, "freshness": 0, "business_impact": 0, "severity": 40},
            "trends": [],
            "recovery_rate": 0,
            "last_success_ts": None,
        }


risk_engine_v2 = RiskEngineV2()
