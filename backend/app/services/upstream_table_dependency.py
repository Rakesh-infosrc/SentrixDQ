"""
Upstream table DQ gate for scheduled runs.

When the schedule enables upstream table health and lists tables, the latest DQ run
for each upstream table must exist and must not contain FAIL/ERROR rule statuses.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.services.platform.store_factory import get_results_store
from app.services.results_store import get_run, get_table_history

logger = logging.getLogger(__name__)

HISTORY_LOOKBACK_DAYS = 30


@dataclass(frozen=True)
class UpstreamTableDependencySkip:
    """First upstream table that blocks the scheduled downstream run."""

    detail: str
    """Human-readable explanation without the leading 'Skipped because…' sentence."""
    upstream_rules_failed: bool
    """True when FAIL/ERROR (or failed_count) on the upstream latest run; False for missing history/metadata."""


def should_verify_upstream_table_rules(
    dependency_config: dict[str, Any] | None, current_table_name: str
) -> bool:
    if not dependency_config or dependency_config.get("upstream_enabled") is False:
        return False
    return bool(_upstream_table_names(dependency_config, current_table_name))


def upstream_tables_block_info(
    *,
    env: str,
    datasource: str,
    current_table: str,
    dependency_config: dict[str, Any],
    settings: Settings | None = None,
) -> UpstreamTableDependencySkip | None:
    """
    If upstream gating applies and any linked table is not healthy, return structured skip info;
    otherwise None (allow the scheduled run to continue).
    """
    settings = settings or get_settings()
    if not should_verify_upstream_table_rules(dependency_config, current_table):
        return None
    for ut in _upstream_table_names(dependency_config, current_table):
        sk = _single_upstream_skip(env, datasource, ut, settings)
        if sk:
            return sk
    return None


def upstream_tables_block_reason(
    *,
    env: str,
    datasource: str,
    current_table: str,
    dependency_config: dict[str, Any],
    settings: Settings | None = None,
) -> str | None:
    """Backward-compatible: returns detail only (no leading skip prefix). Prefer upstream_tables_block_info."""
    info = upstream_tables_block_info(
        env=env,
        datasource=datasource,
        current_table=current_table,
        dependency_config=dependency_config,
        settings=settings,
    )
    return info.detail if info else None


def _upstream_table_names(dc: dict[str, Any], current_table: str) -> list[str]:
    raw: list[str] = []
    for x in dc.get("table_names") or []:
        if x and str(x).strip():
            raw.append(str(x).strip())
    one = dc.get("table_name")
    if isinstance(one, str) and one.strip():
        s = one.strip()
        if s not in raw:
            raw.append(s)
    cur = current_table.strip().lower()
    out: list[str] = []
    seen: set[str] = set()
    for n in raw:
        if n.lower() == cur:
            continue
        k = n.lower()
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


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


def _single_upstream_skip(
    env: str, datasource: str, upstream_table: str, settings: Settings
) -> UpstreamTableDependencySkip | None:
    latest = _fetch_latest_run_row(env, datasource, upstream_table, settings)
    if not latest:
        return UpstreamTableDependencySkip(
            detail=(
                f"Linked upstream table '{upstream_table}' has no DQ run in the last "
                f"{HISTORY_LOOKBACK_DAYS} days, so this scheduled run cannot be confirmed safe."
            ),
            upstream_rules_failed=False,
        )

    fc = latest.get("failed_count")
    if fc is not None and int(fc) > 0:
        return UpstreamTableDependencySkip(
            detail=(
                f"Linked upstream table '{upstream_table}' has failed rules on its latest DQ run "
                f"(failed_count={fc})."
            ),
            upstream_rules_failed=True,
        )

    execution_id = str(latest.get("execution_id") or "")
    if not execution_id:
        return UpstreamTableDependencySkip(
            detail=f"Linked upstream table '{upstream_table}' is missing execution_id on its latest run.",
            upstream_rules_failed=False,
        )

    rules = _load_rule_rows(env, datasource, upstream_table, latest, settings)
    if not rules:
        return UpstreamTableDependencySkip(
            detail=(
                f"Linked upstream table '{upstream_table}' has no per-rule results for its latest run "
                "(cannot verify rule outcomes)."
            ),
            upstream_rules_failed=False,
        )

    for r in rules:
        if _rule_failure(r.get("status")):
            rid = r.get("rule_id")
            st = r.get("status")
            return UpstreamTableDependencySkip(
                detail=(
                    f"Linked upstream table '{upstream_table}' has a failing rule on its latest run: "
                    f"rule_id={rid}, status={st}."
                ),
                upstream_rules_failed=True,
            )
    return None
