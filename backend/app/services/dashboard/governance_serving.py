"""Fast governance hub assembly (summary-based, no per-table BQ/lineage)."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from app.domain.incident_models import IncidentStatus
from app.services.cache.metadata.service import get_metadata_cache_service

logger = logging.getLogger(__name__)


def governance_cache_clear() -> None:
    get_metadata_cache_service().invalidate_prefix("dashboard:governance:")


def governance_cache_get(key: str) -> dict[str, Any] | None:
    svc = get_metadata_cache_service()
    entry = svc._provider.get(key)  # noqa: SLF001
    if not entry:
        return None
    val = entry.value
    return dict(val) if isinstance(val, dict) else val


def governance_cache_set(key: str, payload: dict[str, Any]) -> None:
    get_metadata_cache_service().put(key, payload, namespace="dashboard")


def build_incident_map(all_incidents: list[Any]) -> dict[str, list[Any]]:
    incident_map: dict[str, list[Any]] = {}
    for inc in all_incidents:
        try:
            ds_inc = getattr(inc, "datasource", "unknown")
            tn_inc = getattr(inc, "table_name", "unknown")
            key = f"{ds_inc}:{tn_inc}"
            incident_map.setdefault(key, []).append(inc)
        except Exception:
            continue
    return incident_map


def build_team_map(all_teams: list[Any]) -> dict[str, str]:
    team_map: dict[str, str] = {}
    for t in all_teams:
        try:
            tid = getattr(t, "team_id", None)
            if tid:
                team_map[tid] = getattr(t, "name", "Unknown Team")
        except Exception:
            continue
    return team_map


def _normalize_app_refs(app: Any) -> list[dict[str, Any]]:
    app_refs: list[dict[str, Any]] = []
    for table_ref in app.table_refs or []:
        if hasattr(table_ref, "model_dump"):
            app_refs.append(table_ref.model_dump())
        elif isinstance(table_ref, dict):
            app_refs.append(table_ref)
        elif isinstance(table_ref, str) and app.connection_id and ":" in table_ref:
            ds_ref, tn_ref = table_ref.split(":", 1)
            app_refs.append(
                {
                    "connection_id": app.connection_id,
                    "datasource": ds_ref,
                    "table_name": tn_ref,
                }
            )
    return app_refs


def build_app_table_index(all_apps: list[Any], team_map: dict[str, str]) -> dict[tuple[Any, Any, Any], dict[str, Any]]:
    """Map (connection_id, datasource, table_name) -> application metadata."""
    idx: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    for app in all_apps:
        app_refs = _normalize_app_refs(app)
        team_name = team_map.get(app.team_owner_id, "Unknown Team") if app.team_owner_id else None
        for tr in app_refs:
            k = (tr.get("connection_id"), tr.get("datasource"), tr.get("table_name"))
            idx[k] = {"application": app.name, "team_name": team_name}
    return idx


def lightweight_risk_from_summary(asset: dict[str, Any]) -> dict[str, Any]:
    """Derive list-view risk from summary fields (no BQ/lineage)."""
    if asset.get("status") == "NOT_MONITORED":
        return {"risk_score": None, "risk_delta": 0}
    failed = effective_fail_count_24h(asset)
    dq_raw = asset.get("latest_dq_score", asset.get("dq_score"))
    try:
        dq_val = float(dq_raw) if dq_raw is not None else 100.0
    except (TypeError, ValueError):
        dq_val = 100.0
    score = max(0.0, min(99.0, (100.0 - dq_val) * 0.6 + failed * 7.0))
    return {"risk_score": round(score, 1), "risk_delta": 0}


def summary_is_monitored_candidate(
    asset: dict[str, Any],
    incident_map: dict[str, list[Any]],
    *,
    failure_window_minutes: int = 24 * 60,
) -> bool:
    """Cheap pre-filter before enrichment (monitored / failure-tables mode)."""
    return summary_failure_in_window(
        asset,
        incident_map=incident_map,
        failure_window_minutes=failure_window_minutes,
    )


def summary_failure_in_window(
    asset: dict[str, Any],
    *,
    incident_map: dict[str, list[Any]],
    failure_window_minutes: int,
) -> bool:
    """True when Firestore summary or an active incident falls inside the dashboard window."""
    window_mins = max(60, int(failure_window_minutes))
    if effective_fail_count_24h(asset, window_minutes=window_mins) > 0:
        return True
    ds = asset.get("datasource", "")
    tn = asset.get("table_name", "")
    ref = f"{ds}:{tn}"
    incs = incident_map.get(ref) or []
    active = [i for i in incs if i.status not in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED)]
    if not active:
        return False
    latest_inc = max(
        active,
        key=lambda x: (x.created_at.timestamp() if isinstance(x.created_at, datetime) else 0),
    )
    inc_ts = getattr(latest_inc, "created_at", None)
    if not inc_ts:
        return True
    if not inc_ts.tzinfo:
        inc_ts = inc_ts.replace(tzinfo=timezone.utc)
    age_min = int((datetime.now(timezone.utc) - inc_ts).total_seconds() / 60)
    return age_min <= window_mins


def merge_failure_table_rows(
    postgres_rows: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    *,
    incident_map: dict[str, list[Any]],
    failure_window_minutes: int,
) -> list[dict[str, Any]]:
    """Union Cloud SQL latest-run failures with Firestore summary snapshots (deduped)."""
    window_mins = max(60, int(failure_window_minutes))
    seen: set[tuple[Any, Any, Any]] = set()
    merged: list[dict[str, Any]] = []

    for row in postgres_rows:
        ds = str(row.get("datasource") or "").lower()
        tn = row.get("table_name")
        cid = row.get("connection_id")
        key = (ds, tn, cid)
        if key in seen:
            continue
        seen.add(key)
        merged.append(row)

    for s in summaries:
        if not isinstance(s, dict):
            continue
        if not summary_failure_in_window(
            s, incident_map=incident_map, failure_window_minutes=window_mins
        ):
            continue
        ds = str(s.get("datasource", "")).lower()
        tn = s.get("table_name")
        cid = s.get("connection_id")
        key = (ds, tn, cid)
        if key in seen:
            continue
        seen.add(key)
        merged.append(
            {
                "datasource": ds,
                "table_name": tn,
                "connection_id": cid,
                "latest_execution_id": s.get("latest_execution_id"),
                "latest_ts": s.get("latest_ts"),
                "last_failure_at": s.get("last_failure_at") or s.get("latest_ts"),
                "fail_count_24h": int(s.get("fail_count_24h") or 0),
                "rules_failed": int(s.get("fail_count_24h") or 0),
                "latest_dq_score": s.get("dq_score", s.get("latest_dq_score")),
                "failure_source": "firestore_summary",
            }
        )

    return merged


def _minutes_since_timestamp(ts_raw: Any) -> int | None:
    if not ts_raw:
        return None
    try:
        raw = str(ts_raw)
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        lf = datetime.fromisoformat(raw)
        if not lf.tzinfo:
            lf = lf.replace(tzinfo=timezone.utc)
        return int((datetime.now(timezone.utc) - lf).total_seconds() / 60)
    except Exception:
        return None


def _minutes_since_failure(asset: dict[str, Any]) -> int | None:
    """Recency of last failure; falls back to latest run time when last_failure_at was not persisted."""
    mins = _minutes_since_timestamp(asset.get("last_failure_at"))
    if mins is not None:
        return mins
    if int(asset.get("fail_count_24h") or 0) > 0:
        return _minutes_since_timestamp(asset.get("latest_ts"))
    return None


def _rolling_fail_count_for_window(asset: dict[str, Any], *, window_minutes: int) -> int:
    """Rolling rule-failure count stored on table_summaries for the selected dashboard window."""
    window_hours = max(1, int(window_minutes) // 60)
    if window_hours <= 24:
        return int(asset.get("fail_count_24h_window") or 0)
    if window_hours <= 168:
        return int(asset.get("fail_count_7d") or 0)
    if window_hours <= 720:
        return int(asset.get("fail_count_30d") or 0)
    return int(asset.get("fail_count_30d") or asset.get("fail_count_7d") or 0)


def effective_fail_count_24h(asset: dict[str, Any], *, window_minutes: int = 24 * 60) -> int:
    """
    Failures visible in the dashboard time window.

    Prefers rolling counts persisted on ``table_summaries`` (any failure in window).
    Falls back to the latest-run ``fail_count_24h`` when rolling stats are absent.
    """
    window_mins = max(60, int(window_minutes))
    rolling = _rolling_fail_count_for_window(asset, window_minutes=window_mins)
    if rolling > 0:
        mins = _minutes_since_failure(asset)
        if mins is None:
            return rolling
        if mins <= window_mins:
            return rolling
        return 0

    raw = int(asset.get("fail_count_24h") or 0)
    if raw <= 0:
        return 0
    mins = _minutes_since_failure(asset)
    if mins is None:
        return 0
    if mins > window_mins:
        return 0
    return raw


def enrich_governance_asset(
    asset: dict[str, Any],
    *,
    app_index: dict[tuple[Any, Any, Any], dict[str, Any]],
    incident_map: dict[str, list[Any]],
    rules_total_map: dict[str, int],
    failure_window_minutes: int = 24 * 60,
) -> dict[str, Any]:
    ds = asset.get("datasource", "")
    tn = asset.get("table_name", "")
    cid = asset.get("connection_id")

    risk_data = lightweight_risk_from_summary(asset)
    if asset.get("latest_execution_id") and asset.get("rules_failed") is not None:
        failed_from_run = int(asset.get("rules_failed") or 0)
        fail_count_initial = failed_from_run
        failure_rate_initial = asset.get("failure_rate")
    else:
        failed_from_run = effective_fail_count_24h(
            asset, window_minutes=max(60, int(failure_window_minutes))
        )
        fail_count_initial = failed_from_run
        failure_rate_initial = None

    gov_asset: dict[str, Any] = {
        **asset,
        "risk_score": risk_data["risk_score"],
        "risk_delta": risk_data["risk_delta"],
        "application": "Unknown",
        "severity": "P3",
        "has_active_incident": False,
        "minutes_since_failure": _minutes_since_failure(asset),
        "sla_status": None,
        "rules_total": asset.get("rules_total"),
        "rules_failed": fail_count_initial,
        "fail_count_24h": fail_count_initial,
        "failure_rate": failure_rate_initial,
    }

    app_meta = app_index.get((cid, ds, tn))
    if app_meta:
        gov_asset["application"] = app_meta.get("application") or "Unknown"
        if app_meta.get("team_name"):
            gov_asset["team_name"] = app_meta["team_name"]

    ref = f"{ds}:{tn}"
    if ref in incident_map:
        active = [i for i in incident_map[ref] if i.status not in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED)]
        if active:
            active_sorted = sorted(
                active,
                key=lambda x: (x.created_at.timestamp() if isinstance(x.created_at, datetime) else 0),
                reverse=True,
            )
            latest = active_sorted[0]
            gov_asset["incident"] = latest.model_dump(mode="json")
            gov_asset["has_active_incident"] = True
            gov_asset["severity"] = latest.severity.value if latest.severity else "P3"
            gov_asset["sla_status"] = getattr(latest, "sla_status", None) or getattr(
                latest, "current_sla_health", None
            )
        else:
            gov_asset["sla_status"] = "HEALTHY"
    else:
        gov_asset["sla_status"] = "HEALTHY"

    try:
        rules_total = rules_total_map.get(f"{str(ds).lower()}:{tn}:{cid}")
        if rules_total is not None:
            gov_asset["rules_total"] = int(rules_total)
            rules_failed = int(gov_asset.get("rules_failed") or 0)
            gov_asset["failure_rate"] = round(float(rules_failed) / float(max(1, rules_total)), 4)
    except Exception:
        pass

    return gov_asset


def is_failure_table(
    asset: dict[str, Any],
    *,
    failure_window_minutes: int = 24 * 60,
) -> bool:
    if asset.get("latest_execution_id") and int(asset.get("rules_failed") or 0) > 0:
        return True
    if effective_fail_count_24h(asset, window_minutes=max(60, int(failure_window_minutes))) > 0:
        return True
    if asset.get("has_active_incident"):
        return True
    if str(asset.get("sla_status") or "").upper() in {"BREACHED", "APPROACHING"}:
        return True
    return False


def failure_sort_key(a: dict[str, Any]) -> tuple:
    failed = int(a.get("fail_count_24h") or 0)
    rate = float(a.get("failure_rate") or 0.0)
    mins = a.get("minutes_since_failure")
    recency = int(mins) if isinstance(mins, int) and mins >= 0 else 10**9
    risk = float(a.get("risk_score") or 0)
    return (-failed, -rate, recency, -risk, str(a.get("table_name") or ""))


def priority_sort_key(a: dict[str, Any]) -> tuple:
    mins = a.get("minutes_since_failure")
    now_failing = 1 if isinstance(mins, int) and mins >= 0 and mins <= 60 else 0
    sla_breach = 1 if str(a.get("sla_status") or "").upper() == "BREACHED" else 0
    active_inc = 1 if a.get("has_active_incident") else 0
    failed_rules = int(a.get("fail_count_24h") or 0)
    risk = float(a.get("risk_score") or 0)
    return (-now_failing, -sla_breach, -active_inc, -failed_rules, -risk, str(a.get("table_name") or ""))


def failure_window_fallback(assets: list[dict[str, Any]]) -> tuple[int, int, int]:
    """Approximate failure counts from summary fields when Postgres is slow."""
    f_1d = sum(int(a.get("fail_count_24h") or 0) for a in assets)
    return f_1d, f_1d, f_1d


def _dedupe_summaries(raw_summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary_map: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    for s in raw_summaries:
        if not isinstance(s, dict):
            continue
        ds = s.get("datasource", "").lower()
        tn = s.get("table_name", "")
        cid = s.get("connection_id")
        key = (ds, tn, cid)
        if cid is None:
            if not any(k[0] == ds and k[1] == tn and k[2] is not None for k in summary_map.keys()):
                summary_map[key] = s
        else:
            legacy_key = (ds, tn, None)
            if legacy_key in summary_map:
                del summary_map[legacy_key]
            summary_map[key] = s
    return list(summary_map.values())


def build_governance_hub_payload(
    *,
    env: str,
    active_ids: list[str] | None,
    mode: str,
    failure_hours: int,
    current_user: Any,
    query_metrics: dict[str, int] | None = None,
    include_enrichment: bool = True,
) -> dict[str, Any]:
    """
    Build governance hub response from ``results.table_summaries`` (+ config for rule counts).

    Does **not** query ``results.table_runs`` or ``results.rule_results`` on page load.
    """
    from app.core.config import get_settings
    from app.services.platform.store_factory import get_config_store, get_summary_store
    from app.services.rbac_scope_service import RbacScopeService

    metrics = query_metrics if query_metrics is not None else {}
    metrics.setdefault("delta_queries", 0)

    def _bump(n: int = 1) -> None:
        metrics["delta_queries"] = int(metrics.get("delta_queries", 0)) + n

    all_incidents: list[Any] = []
    all_apps: list[Any] = []
    all_teams: list[Any] = []
    platform = (get_settings().platform or "").lower()
    if include_enrichment and platform != "databricks":
        try:
            from app.core.container import get_app_repository, get_incident_repository, get_team_repository

            all_incidents = get_incident_repository().list_incidents(connection_id=active_ids)
            all_apps = get_app_repository().list_apps(connection_id=active_ids)
            all_teams = get_team_repository().list_teams()
        except Exception as fetch_err:
            logger.warning("[GOVERNANCE] enrichment fetch failed: %s", fetch_err)

    from concurrent.futures import ThreadPoolExecutor

    summary_store = get_summary_store()
    config_store = get_config_store()
    conn_count = max(1, len(active_ids or []))

    def _load_summaries() -> list[dict[str, Any]]:
        return summary_store.list_summaries(env, connection_id=active_ids) or []

    def _load_configs() -> list[dict[str, Any]]:
        return config_store.list_tables_by_connection(env, active_ids)

    with ThreadPoolExecutor(max_workers=2) as pool:
        summaries_future = pool.submit(_load_summaries)
        configs_future = pool.submit(_load_configs)
        raw_summaries = summaries_future.result()
        all_configs = configs_future.result()
    _bump(conn_count * 2)

    all_summaries = _dedupe_summaries(raw_summaries)

    if not RbacScopeService.is_super_admin(current_user):
        all_summaries = [
            s
            for s in all_summaries
            if RbacScopeService.table_allowed(
                current_user,
                s.get("datasource", ""),
                s.get("connection_id"),
                None,
                s.get("table_name", ""),
            )
        ]

    rules_total_map: dict[str, int] = {}
    try:
        for cfg in all_configs:
            ds = str(cfg.get("datasource", "") or "").lower()
            tn = str(cfg.get("table_name", "") or "")
            cid = (cfg.get("config_json", {}) or {}).get("connection_id")
            rules = (cfg.get("config_json", {}) or {}).get("rules", []) or []
            enabled_rules = [r for r in rules if r.get("enabled", True) is not False]
            rules_total_map[f"{ds}:{tn}:{cid}"] = len(enabled_rules)

        if mode == "all":
            summary_keys = {
                f"{s.get('datasource', '').lower()}:{s.get('table_name')}:{s.get('connection_id')}"
                for s in all_summaries
            }
            for cfg in all_configs:
                ds = str(cfg.get("datasource", "") or "").lower()
                tn = str(cfg.get("table_name", "") or "")
                cid = (cfg.get("config_json", {}) or {}).get("connection_id")
                key = f"{ds}:{tn}:{cid}"
                rules = (cfg.get("config_json", {}) or {}).get("rules", []) or []
                enabled_rules = [r for r in rules if r.get("enabled", True) is not False]
                if len(enabled_rules) == 0:
                    continue
                if key not in summary_keys:
                    all_summaries.append(
                        {
                            "datasource": ds,
                            "table_name": tn,
                            "connection_id": cid,
                            "dq_score": None,
                            "status": "NOT_MONITORED",
                        }
                    )
    except Exception as e:
        logger.warning("[GOVERNANCE] config load failed: %s", e)

    incident_map = build_incident_map(all_incidents)
    team_map = build_team_map(all_teams)
    app_index = build_app_table_index(all_apps, team_map)

    window_mins = max(60, int(failure_hours) * 60)
    if mode == "monitored":
        enrich_source = [
            s
            for s in all_summaries
            if summary_is_monitored_candidate(
                s,
                incident_map,
                failure_window_minutes=window_mins,
            )
        ]
    else:
        enrich_source = list(all_summaries)

    governance_assets: list[dict[str, Any]] = []
    for asset in enrich_source:
        try:
            governance_assets.append(
                enrich_governance_asset(
                    asset,
                    app_index=app_index,
                    incident_map=incident_map,
                    rules_total_map=rules_total_map,
                    failure_window_minutes=window_mins,
                )
            )
        except Exception as e:
            logger.error("Error enriching %s: %s", asset.get("table_name"), e)
            governance_assets.append(asset)

    def _asset_has_rules_or_activity(a: dict[str, Any]) -> bool:
        rules_total = a.get("rules_total")
        if rules_total is not None and int(rules_total) > 0:
            return True
        if a.get("latest_execution_id") or a.get("latest_ts"):
            return True
        if effective_fail_count_24h(a, window_minutes=window_mins) > 0:
            return True
        return int(a.get("fail_count_24h") or 0) > 0 or bool(a.get("has_active_incident"))

    governance_assets = [a for a in governance_assets if _asset_has_rules_or_activity(a)]

    inventory_total = len(all_summaries)
    inventory_monitored = len(
        [s for s in all_summaries if str(s.get("status") or "").upper() != "NOT_MONITORED"]
    )
    failure_tables_count = sum(
        1 for a in governance_assets if is_failure_table(a, failure_window_minutes=window_mins)
    )

    if mode == "monitored":
        governance_assets = [
            a
            for a in governance_assets
            if is_failure_table(a, failure_window_minutes=window_mins)
        ]
        governance_assets.sort(key=failure_sort_key)
    else:
        governance_assets.sort(key=priority_sort_key)

    f_1d, f_7d, f_30d = failure_window_fallback(governance_assets)

    return {
        "assets": governance_assets[:200],
        "summary": {
            "fail_count_1d": f_1d,
            "fail_count_7d": f_7d,
            "fail_count_30d": f_30d,
            "active_incidents_count": len(
                [
                    i
                    for i in all_incidents
                    if getattr(i, "status", None)
                    not in [IncidentStatus.RESOLVED, IncidentStatus.CLOSED]
                ]
            ),
            "total_tables": inventory_total,
            "monitored_tables": inventory_monitored,
            "failure_tables": len(governance_assets) if mode == "monitored" else failure_tables_count,
        },
        "scope": {"applied_connection_ids": active_ids},
        "_build_meta": {
            "source": "table_summaries",
            "platform": (get_settings().platform or "").lower(),
            "delta_queries": int(metrics.get("delta_queries", 0)),
        },
    }
