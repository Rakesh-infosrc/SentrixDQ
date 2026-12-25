"""Live computation for asset governance drilldown (used by API + snapshot materialization)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.domain.incident_models import IncidentStatus
from app.domain.models import DatasourceType
from app.services.incident_service import incident_service

logger = logging.getLogger(__name__)

# Module-level connection hint cache (same as routes_dashboard)
_CONN_CACHE: dict[str, str] = {}


def _serialize_incident(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return obj


async def compute_asset_governance_summary(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    from app.services.results_store import (
        count_rule_failures,
        get_drilldown_failed_rules,
        get_latest_table_stats,
        get_table_failure_streak,
        get_table_history,
    )

    if not connection_id:
        if table_name in _CONN_CACHE:
            connection_id = _CONN_CACHE[table_name]
        else:
            try:
                from app.services.platform.store_factory import get_summary_store

                assets = get_summary_store().list_summaries("DEV", datasource)
                for a in assets:
                    if a.get("table_name") == table_name:
                        connection_id = a.get("connection_id")
                        if connection_id:
                            _CONN_CACHE[table_name] = connection_id
                        break
            except Exception:
                pass

    async def fetch_failure_snapshot() -> dict[str, int]:
        tasks = [
            asyncio.to_thread(
                count_rule_failures,
                datasource=datasource,
                table_name=table_name,
                hours=24,
                connection_id=connection_id,
            ),
            asyncio.to_thread(
                count_rule_failures,
                datasource=datasource,
                table_name=table_name,
                hours=168,
                connection_id=connection_id,
            ),
            asyncio.to_thread(
                count_rule_failures,
                datasource=datasource,
                table_name=table_name,
                hours=360,
                connection_id=connection_id,
            ),
            asyncio.to_thread(
                count_rule_failures,
                datasource=datasource,
                table_name=table_name,
                hours=720,
                connection_id=connection_id,
            ),
        ]
        results = await asyncio.gather(*tasks)
        return {"1d": results[0], "7d": results[1], "15d": results[2], "30d": results[3]}

    async def fetch_config() -> Any:
        try:
            from app.services.config_store import load_table_config

            return await asyncio.to_thread(load_table_config, DatasourceType(datasource), table_name)
        except Exception:
            return None

    async def fetch_history() -> list[Any]:
        return await asyncio.to_thread(get_table_history, datasource, table_name, days=30, connection_id=connection_id)

    async def fetch_stats() -> dict[str, Any]:
        return await asyncio.to_thread(get_latest_table_stats, datasource, table_name, connection_id=connection_id)

    async def fetch_incidents() -> list[Any]:
        try:
            incidents = await asyncio.to_thread(incident_service.list_incidents)
            return [
                i
                for i in incidents
                if i.datasource == datasource
                and i.table_name == table_name
                and (not connection_id or i.connection_id == connection_id)
            ]
        except Exception:
            return []

    snapshot, config, history, stats, incidents = await asyncio.gather(
        fetch_failure_snapshot(),
        fetch_config(),
        fetch_history(),
        fetch_stats(),
        fetch_incidents(),
    )

    if snapshot["1d"] == 0 and stats.get("failed", 0) > 0:
        if stats.get("last_run"):
            snapshot["1d"] = stats["failed"]

    streak = await asyncio.to_thread(get_table_failure_streak, datasource, table_name, connection_id=connection_id)

    rule_wise_failures: list[Any] = []
    try:
        rule_wise_failures = await asyncio.to_thread(
            get_drilldown_failed_rules,
            datasource,
            table_name,
            connection_id,
            history_days=90,
            window_days=90,
        )
        if rule_wise_failures:
            from app.services.config_store import enrich_rule_metadata

            rule_wise_failures = enrich_rule_metadata(rule_wise_failures)
    except Exception as e:
        logger.warning("Failed to fetch detailed failures for %s: %s", table_name, e)

    rca_summary = "All data quality checks passed in latest run."
    if history and not rule_wise_failures:
        latest_status = history[0].get("metadata", {}).get("table_status", "PASS")
        if latest_status != "PASS":
            rca_summary = "Technical failure during rule execution; check logs."

    if rule_wise_failures:
        interpretations: list[str] = []
        seen_types: set[str] = set()
        for rf in rule_wise_failures:
            exp = (rf.get("expectation") or rf.get("rule_id") or "").lower()
            details = rf.get("details") or {}
            col = details.get("column", "table")

            key = None
            if "not_be_null" in exp or "null" in exp:
                key = f"Column '{col}' contains NULL values."
            elif "unique" in exp or "distinct" in exp or "duplicate" in exp:
                key = f"Duplicate records found in '{col}'."
            elif "match" in exp or "regex" in exp:
                key = f"Invalid format/pattern in '{col}'."
            elif "between" in exp or "range" in exp:
                key = f"Out-of-range values detected in '{col}'."
            elif "count" in exp or "size" in exp:
                key = f"Unexpected row count or volume in '{col}'."

            if key and key not in seen_types:
                interpretations.append(key)
                seen_types.add(key)

        if interpretations:
            rca_summary = " ".join(interpretations)
        elif rule_wise_failures:
            rca_summary = f"{len(rule_wise_failures)} rule(s) failed; check the Rules tab for specific details."

    active_incident = None
    try:
        active_incident = next((i for i in incidents if i.status != IncidentStatus.RESOLVED), None)
    except Exception:
        pass

    dq_score: float | None = None
    if isinstance(stats, dict) and stats.get("dq_score") is not None:
        try:
            dq_score = round(float(stats["dq_score"]), 1)
        except (TypeError, ValueError):
            dq_score = None

    return {
        "datasource": datasource,
        "table_name": table_name,
        "failure_snapshot": snapshot,
        "failure_streak": streak,
        "config": config.model_dump(mode="json") if config else None,
        "history": history,
        "latest_stats": stats,
        "rule_wise_failures": rule_wise_failures,
        "incident": _serialize_incident(active_incident),
        "all_incidents": [_serialize_incident(i) for i in incidents],
        "explanation_summary": rca_summary or "Analyzing rule failures...",
        **({"dq_score": dq_score} if dq_score is not None else {}),
    }
