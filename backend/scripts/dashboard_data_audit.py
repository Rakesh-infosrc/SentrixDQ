"""Dashboard data validation audit — read-only diagnostics."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
load_dotenv(BACKEND / ".env")

CONNECTION_ID = "5402b4d3-7e6e-48fc-8138-eaad53fcec90"
API_BASE = "http://127.0.0.1:8002"
FAILURE_HOURS = 24  # Dashboard default timeRange=24H


def _classify(seconds: float) -> str:
    if seconds < 2:
        return "GREEN"
    if seconds <= 10:
        return "YELLOW"
    return "RED"


def _json(obj: object) -> str:
    return json.dumps(obj, indent=2, default=str)


def audit_delta_tables(catalog: str, client) -> dict:
    from app.providers.databricks.sql_client import quote_fqn

    tables = [
        ("results", "table_runs"),
        ("results", "rule_results"),
        ("results", "table_summaries"),
        ("results", "score_history"),
        ("snapshots", "widget_snapshots"),
    ]
    out: dict = {"catalog": catalog, "tables": {}}
    for schema, table in tables:
        fqn = quote_fqn(catalog, schema, table)
        entry: dict = {"fqn": fqn}
        try:
            cnt = client.fetch_one(f"SELECT COUNT(*) AS c FROM {fqn}")
            entry["row_count"] = int((cnt or {}).get("c") or 0)
        except Exception as exc:
            entry["row_count"] = None
            entry["count_error"] = str(exc)[:500]
            out["tables"][f"{schema}.{table}"] = entry
            continue

        ts_col = "updated_at" if table == "table_summaries" else (
            "execution_ts" if table in ("table_runs", "rule_results") else (
                "recorded_at" if table == "score_history" else "updated_at"
            )
        )
        try:
            latest = client.fetch_one(
                f"SELECT MAX(`{ts_col}`) AS latest_ts FROM {fqn} "
                f"WHERE `connection_id` = ?",
                (CONNECTION_ID,),
            )
            entry["latest_timestamp"] = (latest or {}).get("latest_ts")
        except Exception:
            try:
                latest = client.fetch_one(f"SELECT MAX(`{ts_col}`) AS latest_ts FROM {fqn}")
                entry["latest_timestamp"] = (latest or {}).get("latest_ts")
            except Exception as exc:
                entry["latest_timestamp"] = None
                entry["latest_error"] = str(exc)[:300]

        try:
            if table == "widget_snapshots":
                sample = client.fetch_all(
                    f"SELECT `snapshot_id`, `widget`, `updated_at`, `ttl_seconds`, "
                    f"LEFT(`document_json`, 200) AS doc_preview "
                    f"FROM {fqn} WHERE `connection_id` = ? OR `document_json` LIKE ? "
                    f"ORDER BY `updated_at` DESC LIMIT 5",
                    (CONNECTION_ID, f"%{CONNECTION_ID[:8]}%"),
                )
            else:
                sample = client.fetch_all(
                    f"SELECT * FROM {fqn} WHERE `connection_id` = ? "
                    f"ORDER BY `{ts_col}` DESC LIMIT 3",
                    (CONNECTION_ID,),
                )
            entry["sample_rows"] = sample
        except Exception as exc:
            entry["sample_rows"] = []
            entry["sample_error"] = str(exc)[:300]

        out["tables"][f"{schema}.{table}"] = entry
    return out


def audit_failing_rules(catalog: str, client) -> dict:
    from app.providers.databricks.results_repository import DatabricksResultsRepository

    repo = DatabricksResultsRepository.for_connection(CONNECTION_ID, "databricks")
    rows_24h = repo.list_failing_tables_latest_run_in_window(hours=FAILURE_HOURS, limit=50)
    rows_168h = repo.list_failing_tables_latest_run_in_window(hours=168, limit=50)

    failed_rules = client.fetch_all(
        f"SELECT `status`, COUNT(*) AS c FROM {repo._fqn('results', 'rule_results')} "
        f"WHERE `connection_id` = ? GROUP BY `status`",
        (CONNECTION_ID,),
    )
    return {
        "governance_sql": "DatabricksResultsRepository.list_failing_tables_latest_run_in_window (CTE latest + JOIN rule_results HAVING rules_failed > 0)",
        "catalog_used_by_repo": repo.runtime.catalog_name,
        "failing_tables_24h": rows_24h,
        "failing_tables_168h": rows_168h,
        "rule_results_by_status": failed_rules,
    }


def audit_governance_pipeline(env: str, failure_hours: int) -> dict:
    from app.services.platform.store_factory import get_summary_store, get_config_store
    from app.services.results_store import list_failing_tables_latest_run_in_window
    from app.services.dashboard.governance_serving import (
        merge_failure_table_rows,
        is_failure_table,
        effective_fail_count_24h,
        build_incident_map,
    )

    active_ids = [CONNECTION_ID]
    window_mins = max(60, failure_hours * 60)

    raw_summaries = get_summary_store().list_summaries(env, connection_id=active_ids) or []
    postgres_rows = list_failing_tables_latest_run_in_window(
        hours=failure_hours, connection_id=active_ids, limit=500
    )
    incident_map = build_incident_map([])
    failing_merged = merge_failure_table_rows(
        postgres_rows, raw_summaries, incident_map=incident_map, failure_window_minutes=window_mins
    )

    filtered_out = []
    kept = []
    for row in failing_merged:
        asset = {**row}
        if is_failure_table(asset, failure_window_minutes=window_mins):
            kept.append({
                "table": f"{asset.get('datasource')}.{asset.get('table_name')}",
                "rules_failed": asset.get("rules_failed"),
                "fail_count_24h": asset.get("fail_count_24h"),
                "latest_ts": asset.get("latest_ts"),
                "last_failure_at": asset.get("last_failure_at"),
                "effective_fail_count_24h": effective_fail_count_24h(asset, window_minutes=window_mins),
            })
        else:
            filtered_out.append({
                "table": f"{asset.get('datasource')}.{asset.get('table_name')}",
                "reason": "is_failure_table returned False",
                "rules_failed": asset.get("rules_failed"),
                "fail_count_24h": asset.get("fail_count_24h"),
                "latest_ts": asset.get("latest_ts"),
                "effective_fail_count_24h": effective_fail_count_24h(asset, window_minutes=window_mins),
            })

    summary_decay = []
    for s in raw_summaries:
        if not isinstance(s, dict):
            continue
        eff = effective_fail_count_24h(s, window_minutes=window_mins)
        raw_fc = int(s.get("fail_count_24h") or 0)
        if raw_fc > 0 or eff > 0:
            summary_decay.append({
                "table": f"{s.get('datasource')}.{s.get('table_name')}",
                "raw_fail_count_24h": raw_fc,
                "effective_fail_count_24h": eff,
                "last_failure_at": s.get("last_failure_at"),
                "latest_ts": s.get("latest_ts"),
                "connection_id": s.get("connection_id"),
            })

    configs = []
    try:
        configs = get_config_store().list_tables_by_connection(env, active_ids) or []
    except Exception as exc:
        configs = [{"error": str(exc)}]

    return {
        "stage_counts": {
            "raw_summaries": len(raw_summaries),
            "postgres_failing_rows": len(postgres_rows),
            "merged_failing": len(failing_merged),
            "after_is_failure_table": len(kept),
            "filtered_out_by_is_failure_table": len(filtered_out),
            "table_configs": len(configs) if isinstance(configs, list) else 0,
        },
        "postgres_failing_rows": postgres_rows,
        "summary_failures_with_decay": summary_decay,
        "kept_assets": kept,
        "filtered_out": filtered_out,
    }


def audit_snapshots(catalog: str, client) -> dict:
    from app.platform.snapshot_freshness import is_snapshot_fresh_by_updated_at
    from app.providers.databricks.sql_client import quote_fqn

    fqn = quote_fqn(catalog, "snapshots", "widget_snapshots")
    rows = client.fetch_all(
        f"SELECT `snapshot_id`, `widget`, `updated_at`, `expires_at`, `snapshot_version`, "
        f"LEFT(`payload_json`, 120) AS preview FROM {fqn} "
        f"ORDER BY `updated_at` DESC LIMIT 30"
    )
    bootstrap_fqn = None
    bootstrap_rows = []
    try:
        from app.core.databricks_config import get_databricks_settings

        boot_cat = get_databricks_settings().default_catalog
        if boot_cat and boot_cat != catalog:
            bootstrap_fqn = quote_fqn(boot_cat, "snapshots", "widget_snapshots")
            bootstrap_rows = client.fetch_all(
                f"SELECT `snapshot_id`, `widget`, `updated_at` FROM {bootstrap_fqn} "
                f"ORDER BY `updated_at` DESC LIMIT 10"
            )
    except Exception:
        pass

    now = datetime.now(timezone.utc)
    widgets: dict = {}
    for row in rows or []:
        widget = str(row.get("widget") or "unknown")
        updated = row.get("updated_at")
        ttl = 90
        age_sec = None
        fresh = False
        if updated:
            if isinstance(updated, str):
                try:
                    updated = datetime.fromisoformat(updated.replace("Z", "+00:00"))
                except Exception:
                    pass
            if hasattr(updated, "tzinfo") and updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            if isinstance(updated, datetime):
                age_sec = (now - updated).total_seconds()
                fresh = is_snapshot_fresh_by_updated_at({"updated_at": updated.isoformat()}, ttl_sec=ttl)
        widgets.setdefault(widget, []).append({
            "snapshot_id": row.get("snapshot_id"),
            "catalog": catalog,
            "updated_at": updated,
            "age_seconds": age_sec,
            "cache_hit_would_be": fresh,
        })
    return {
        "connection_catalog": catalog,
        "connection_catalog_fqn": fqn,
        "widget_snapshots_in_connection_catalog": widgets,
        "bootstrap_catalog_fqn": bootstrap_fqn,
        "bootstrap_catalog_snapshots": bootstrap_rows,
        "note": "Governance uses in-memory cache (60s TTL), NOT widget_snapshots",
    }


def audit_api_performance(connection_id: str) -> dict:
    import urllib.parse
    import urllib.request

    cid_q = urllib.parse.urlencode([("connection_ids", connection_id)])
    endpoints = [
        ("GET /dashboard/shell", f"/dashboard/shell?{cid_q}"),
        ("GET /dashboard/widgets/kpi-context", f"/dashboard/widgets/kpi-context?{cid_q}"),
        (
            "GET /dashboard/governance (monitored 24h)",
            f"/dashboard/governance?{cid_q}&mode=monitored&failure_hours={FAILURE_HOURS}",
        ),
        (
            "GET /dashboard/governance (all 24h)",
            f"/dashboard/governance?{cid_q}&mode=all&failure_hours={FAILURE_HOURS}",
        ),
        ("GET /dashboard/widgets/feed-failures", f"/dashboard/widgets/feed-failures?{cid_q}&limit=20"),
        ("GET /dashboard/widgets/priority-assets", f"/dashboard/widgets/priority-assets?{cid_q}&limit=10"),
        ("GET /dashboard/rule-trends", f"/dashboard/rule-trends?{cid_q}&days=7"),
    ]
    results = []
    for label, path in endpoints:
        url = f"{API_BASE}{path}"
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)
            elapsed = time.perf_counter() - t0
            meta = data.get("_meta") or {}
            results.append({
                "endpoint": label,
                "elapsed_sec": round(elapsed, 3),
                "classification": _classify(elapsed),
                "read_mode": meta.get("read_mode"),
                "snapshot_age_ms": meta.get("snapshot_age_ms"),
                "payload_keys": list(data.keys())[:12],
                "asset_count": len(data.get("assets") or data.get("items") or []),
                "summary": data.get("summary"),
            })
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            results.append({
                "endpoint": label,
                "elapsed_sec": round(elapsed, 3),
                "classification": _classify(elapsed),
                "error": str(exc)[:400],
            })
    return {"api_timings": results}


def audit_rule_failure_chain(catalog: str, client) -> dict:
    """Trace one table with failed rule_results through the pipeline."""
    from app.providers.databricks.results_repository import DatabricksResultsRepository

    repo = DatabricksResultsRepository.for_connection(CONNECTION_ID, "databricks")
    rules_fqn = repo._fqn("results", "rule_results")
    runs_fqn = repo._fqn("results", "table_runs")
    summ_fqn = repo._fqn("results", "table_summaries")

    failed = client.fetch_all(
        f"SELECT `datasource`, `table_name`, `execution_id`, `rule_id`, `status`, "
        f"`execution_ts` FROM {rules_fqn} WHERE `connection_id` = ? "
        f"AND `status` IN ('FAIL', 'ERROR') ORDER BY `execution_ts` DESC LIMIT 5",
        (CONNECTION_ID,),
    )
    if not failed:
        return {"note": "No FAIL/ERROR rows in rule_results for this connection"}

    pick = failed[0]
    ds, tn, eid = pick.get("datasource"), pick.get("table_name"), pick.get("execution_id")

    run_row = client.fetch_one(
        f"SELECT * FROM {runs_fqn} WHERE `execution_id` = ? LIMIT 1", (eid,)
    )
    summary_row = client.fetch_one(
        f"SELECT * FROM {summ_fqn} WHERE `connection_id` = ? AND `datasource` = ? "
        f"AND `table_name` = ? LIMIT 1",
        (CONNECTION_ID, ds, tn),
    )
    rules_for_exec = client.fetch_all(
        f"SELECT `rule_id`, `status` FROM {rules_fqn} WHERE `execution_id` = ?", (eid,)
    )

    in_failing_query = [
        r for r in repo.list_failing_tables_latest_run_in_window(hours=168, limit=100)
        if r.get("table_name") == tn
    ]

    return {
        "picked_table": f"{ds}.{tn}",
        "execution_id": eid,
        "failed_rule_sample": pick,
        "rule_results_for_execution": rules_for_exec,
        "table_runs_row": run_row,
        "table_summaries_row": summary_row,
        "in_list_failing_tables_168h": in_failing_query,
        "chain_ok": {
            "rule_results_has_fail": bool(failed),
            "table_runs_exists": bool(run_row),
            "table_summaries_exists": bool(summary_row),
            "summary_fail_count": int((summary_row or {}).get("fail_count_24h") or 0),
            "in_governance_failing_query": bool(in_failing_query),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-api", action="store_true", help="Skip HTTP API timing (Delta + pipeline only)")
    parser.add_argument("--connection-id", default=CONNECTION_ID)
    parser.add_argument("--failure-hours", type=int, default=FAILURE_HOURS)
    args = parser.parse_args()
    connection_id = args.connection_id
    failure_hours = args.failure_hours

    from app.core.config import get_settings
    from app.providers.databricks.connection_registry import (
        resolve_catalog_name,
        sql_client_for_connection,
        get_connection_metadata,
    )

    env = get_settings().environment.value
    meta = get_connection_metadata(connection_id)
    catalog = resolve_catalog_name(connection_id) or meta.get("catalog_name")
    client = sql_client_for_connection(connection_id)

    report = {
        "audit_started_at": datetime.now(timezone.utc).isoformat(),
        "step4_connection_scope": {
            "connection_id_registry": connection_id,
            "connection_name": meta.get("connection_name"),
            "catalog_name_from_registry": catalog,
            "allowed_tables": meta.get("allowed_tables"),
        },
        "step1_delta_tables": audit_delta_tables(str(catalog), client),
        "step2_governance_trace": audit_governance_pipeline(env, failure_hours),
        "step2b_failing_query": audit_failing_rules(str(catalog), client),
        "step3_rule_failure_chain": audit_rule_failure_chain(str(catalog), client),
        "step5_snapshots": audit_snapshots(str(catalog), client),
    }
    if not args.skip_api:
        report["step6_api_performance"] = audit_api_performance(connection_id)

    out_path = BACKEND.parent / "docs" / "dashboard_data_audit_report.json"
    out_path.write_text(_json(report), encoding="utf-8")
    print(_json(report))
    print(f"\nWrote {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
