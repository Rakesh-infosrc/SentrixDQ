"""
Informational upstream table DQ health for schedule UI.

Resolves upstream tables from lineage snapshots (not manual config) and reports
latest-run rule failure counts. Does not gate scheduled execution.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.services.platform.store_factory import get_results_store
from app.services.results_store import get_run, get_table_history

logger = logging.getLogger(__name__)

HISTORY_LOOKBACK_DAYS = 30
# Schedule UI panel: avoid unbounded lineage / GCS fan-out (timeouts on slow Warehouses).
MAX_UPSTREAM_TABLES_HEALTH = 40
LINEAGE_PARALLEL_WORKERS = 8


@dataclass(frozen=True)
class UpstreamTableRuleHealth:
    table_name: str
    failed: int
    total: int
    missing_run: bool
    last_run_ts: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _matches(target: str, requested: str) -> bool:
    t = str(target).lower().strip()
    r = str(requested).lower().strip()
    return t == r or t.endswith(f".{r}") or r.endswith(f".{t}")


def _ids_from_dag(cache_data: dict[str, Any] | None, table_name: str) -> list[str]:
    if not cache_data:
        return []
    upstream_ids: list[str] = []
    upstream_ids.extend(cache_data.get("upstream") or [])
    dag = cache_data.get("lineage_dag") or {}
    edges = dag.get("edges", []) or []
    if edges:
        upstream_ids.extend([e["source"] for e in edges if _matches(e.get("target", ""), table_name)])
    return upstream_ids


def resolve_upstream_table_names(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
) -> tuple[list[str], bool]:
    """Returns (upstream_fqns, truncated) — cache / snapshot / legacy doc only (no live UC/SQL)."""
    from app.cache.lineage_redis_cache import redis_get_lineage_snapshot
    from app.core.config import get_settings
    from app.services.dashboard_lineage_service import DashboardLineageService
    from app.core.container import get_snapshot_repository

    settings = get_settings()
    snapshots = get_snapshot_repository()
    env = settings.environment.value
    conn_key = (connection_id or "").strip()
    if conn_key == "default" or not conn_key:
        try:
            conn_key = DashboardLineageService()._get_best_connection_id() or ""
        except Exception:
            conn_key = ""

    upstream_ids: list[str] = []

    try:
        rpayload = redis_get_lineage_snapshot(env, datasource, conn_key or None, table_name)
        if isinstance(rpayload, dict):
            upstream_ids.extend(list(rpayload.get("upstream_table_ids") or []))
            if not upstream_ids:
                upstream_ids.extend(_ids_from_dag(rpayload, table_name))
    except Exception as e:
        logger.debug("Redis lineage read failed for %s: %s", table_name, e)

    if not upstream_ids:
        try:
            snap = snapshots.read_lineage_snapshot(datasource, conn_key, table_name)
            if snap:
                payload = dict(snap.get("payload") or {})
                upstream_ids.extend(list(payload.get("upstream_table_ids") or []))
                if not upstream_ids:
                    upstream_ids.extend(_ids_from_dag(payload, table_name))
        except Exception as e:
            logger.debug("Firestore lineage snapshot read failed for %s: %s", table_name, e)

    if not upstream_ids:
        try:
            cache = DashboardLineageService().get_lineage_for_table(table_name)
            if cache:
                upstream_ids.extend(_ids_from_dag(cache, table_name))
        except Exception as e:
            logger.debug("Legacy dashboard lineage read failed for %s: %s", table_name, e)

    # Intentionally no Unity Catalog / Databricks SQL fallback here: synchronous warehouse
    # queries regularly exceed HTTP client timeouts. Use KPI lineage sync or snapshots instead.

    cur = table_name.strip().lower()
    out: list[str] = []
    seen: set[str] = set()
    for name in upstream_ids:
        n = str(name).strip()
        if not n:
            continue
        k = n.lower()
        if k == cur or k in seen:
            continue
        seen.add(k)
        out.append(n)

    truncated = len(out) > MAX_UPSTREAM_TABLES_HEALTH
    if truncated:
        out = out[:MAX_UPSTREAM_TABLES_HEALTH]

    return out, truncated


def _parse_ts(ts_raw: Any) -> datetime | None:
    if ts_raw is None:
        return None
    if isinstance(ts_raw, datetime):
        dt = ts_raw
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    try:
        s = str(ts_raw).replace("Z", "+00:00")
        ts = datetime.fromisoformat(s)
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts
    except Exception:
        return None


def _rule_failure(status: Any) -> bool:
    s = str(status or "").upper().replace("RULESTATUS.", "")
    return s in ("FAIL", "ERROR")


def _fetch_latest_run_row(
    env: str, datasource: str, upstream_table: str, settings: Settings
) -> dict[str, Any] | None:
    rows: list[dict[str, Any]] = []
    if settings.enable_s3_history:
        try:
            rows = get_results_store().read_last_n_days(
                env, datasource, upstream_table, days=HISTORY_LOOKBACK_DAYS
            )
        except Exception as e:
            logger.debug("GCS history read failed for %s/%s: %s", datasource, upstream_table, e)
            rows = []
    if not rows:
        try:
            rows = get_table_history(datasource, upstream_table, HISTORY_LOOKBACK_DAYS)
        except Exception as e:
            logger.debug("SQLite history read failed for %s/%s: %s", datasource, upstream_table, e)
            rows = []
    if not rows:
        return None

    exact = [
        r
        for r in rows
        if str(r.get("table_name", "")).strip().lower() == upstream_table.strip().lower()
    ]
    pool = exact if exact else rows
    return pool[0]


def _load_rule_rows(
    env: str,
    datasource: str,
    upstream_table: str,
    latest: dict[str, Any],
    settings: Settings,
) -> list[dict[str, Any]]:
    execution_id = str(latest.get("execution_id") or "")
    ts_raw = latest.get("execution_ts") or latest.get("ts")
    execution_ts = _parse_ts(ts_raw)
    if settings.enable_s3_history and execution_ts and execution_id:
        try:
            return get_results_store().read_rule_results_for_execution(
                env=env,
                datasource=datasource,
                table_name=upstream_table,
                execution_ts=execution_ts,
                execution_id=execution_id,
            )
        except Exception as e:
            logger.debug(
                "GCS rule results read failed for %s/%s exec=%s: %s",
                datasource,
                upstream_table,
                execution_id,
                e,
            )
    if execution_id:
        _, rules = get_run(execution_id)
        return rules
    return []


def latest_rule_counts(
    *,
    env: str,
    datasource: str,
    table_name: str,
    settings: Settings | None = None,
) -> tuple[int, int, bool, str | None]:
    """
    Returns (failed, total, missing_run, last_run_ts_iso).
    """
    settings = settings or get_settings()
    latest = _fetch_latest_run_row(env, datasource, table_name, settings)
    if not latest:
        return 0, 0, True, None

    ts_raw = latest.get("execution_ts") or latest.get("ts")
    execution_ts = _parse_ts(ts_raw)
    last_run_ts = execution_ts.isoformat() if execution_ts else None

    # Prefer aggregate fields on the summary row — avoids loading every rule artifact from GCS/SQLite.
    fc_raw = latest.get("failed_count")
    total_hint = latest.get("rules_count") or latest.get("total_rules")
    if fc_raw is not None and total_hint is not None:
        try:
            failed = int(fc_raw)
            total = int(total_hint)
            return failed, total, False, last_run_ts
        except (TypeError, ValueError):
            pass

    rules = _load_rule_rows(env, datasource, table_name, latest, settings)
    if rules:
        total = len(rules)
        failed = sum(1 for r in rules if _rule_failure(r.get("status")))
        return failed, total, False, last_run_ts

    if fc_raw is not None:
        try:
            failed = int(fc_raw)
        except (TypeError, ValueError):
            failed = 0
        try:
            total = int(total_hint) if total_hint is not None else max(failed, 0)
        except (TypeError, ValueError):
            total = max(failed, 0)
        return failed, total, False, last_run_ts

    return 0, 0, False, last_run_ts


def _upstream_health_shape_ok(payload: dict[str, Any]) -> bool:
    return isinstance(payload.get("upstream"), list) and bool(str(payload.get("target_table") or "").strip())


def _with_cache_meta(payload: dict[str, Any], cache: str) -> dict[str, Any]:
    out = dict(payload)
    prev = dict(out["_meta"]) if isinstance(out.get("_meta"), dict) else {}
    prev["cache"] = cache
    out["_meta"] = prev
    return out


def compute_upstream_health_for_table(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    env = settings.environment.value
    upstream_names, lineage_truncated = resolve_upstream_table_names(
        datasource=datasource,
        connection_id=connection_id,
        table_name=table_name,
    )

    def _counts_for(upstream_table: str) -> UpstreamTableRuleHealth:
        failed, total, missing_run, last_run_ts = latest_rule_counts(
            env=env,
            datasource=datasource,
            table_name=upstream_table,
            settings=settings,
        )
        return UpstreamTableRuleHealth(
            table_name=upstream_table,
            failed=failed,
            total=total,
            missing_run=missing_run,
            last_run_ts=last_run_ts,
        )

    rows: list[UpstreamTableRuleHealth] = []
    if not upstream_names:
        pass
    elif len(upstream_names) <= 4:
        for ut in upstream_names:
            rows.append(_counts_for(ut))
    else:
        workers = max(1, min(LINEAGE_PARALLEL_WORKERS, len(upstream_names)))
        results: dict[str, UpstreamTableRuleHealth] = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_counts_for, ut): ut for ut in upstream_names}
            for fut in as_completed(futs):
                ut = futs[fut]
                try:
                    results[ut] = fut.result()
                except Exception as e:
                    logger.debug("upstream DQ counts failed for %s: %s", ut, e)
                    results[ut] = UpstreamTableRuleHealth(
                        table_name=ut,
                        failed=0,
                        total=0,
                        missing_run=True,
                    )
        for ut in upstream_names:
            rows.append(results.get(ut, UpstreamTableRuleHealth(table_name=ut, failed=0, total=0, missing_run=True)))

    return {
        "target_table": table_name,
        "datasource": datasource,
        "connection_id": connection_id,
        "upstream": [r.to_dict() for r in rows],
        "lineage_empty": len(upstream_names) == 0,
        "lineage_truncated": lineage_truncated,
        "upstream_max_shown": MAX_UPSTREAM_TABLES_HEALTH,
    }


def get_upstream_health_for_table(
    *,
    datasource: str,
    connection_id: str,
    table_name: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    env = settings.environment.value
    conn_key = (connection_id or "").strip()

    from app.cache.upstream_health_redis_cache import redis_get_upstream_health, redis_set_upstream_health

    cached = redis_get_upstream_health(env, datasource, conn_key or None, table_name)
    if isinstance(cached, dict) and _upstream_health_shape_ok(cached):
        return _with_cache_meta(cached, "redis")

    snap_ttl = max(30, int(settings.upstream_health_snapshot_ttl_seconds))
    try:
        from app.core.container import get_snapshot_repository

        snapshots = get_snapshot_repository()
        envelope = snapshots.read_upstream_health_snapshot(env, datasource, conn_key, table_name)
        if envelope and snapshots.is_upstream_health_snapshot_fresh(envelope, ttl_sec=snap_ttl):
            raw = envelope.get("payload") or {}
            if isinstance(raw, dict) and _upstream_health_shape_ok(raw):
                redis_set_upstream_health(env, datasource, conn_key or None, table_name, raw)
                return _with_cache_meta(raw, "firestore")
    except Exception as e:
        logger.debug("Firestore upstream health read failed for %s: %s", table_name, e)

    computed = compute_upstream_health_for_table(
        datasource=datasource,
        connection_id=connection_id,
        table_name=table_name,
        settings=settings,
    )
    try:
        from app.core.container import get_snapshot_repository

        snapshots = get_snapshot_repository()
        clean = {k: v for k, v in computed.items() if k != "_meta"}
        snapshots.write_upstream_health_snapshot(
            env=env,
            datasource=datasource,
            connection_key=conn_key,
            table_name=table_name,
            ttl_seconds=snap_ttl,
            snapshot_version=1,
            payload=clean,
        )
    except Exception as e:
        logger.debug("Firestore upstream health write failed for %s: %s", table_name, e)

    redis_set_upstream_health(env, datasource, conn_key or None, table_name, computed)
    return _with_cache_meta(computed, "miss")
