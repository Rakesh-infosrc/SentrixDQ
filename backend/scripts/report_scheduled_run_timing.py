#!/usr/bin/env python3
"""Report per-rule and overall timing for a scheduled table run (Spark vs SQL).

Usage (from backend/):
  python scripts/report_scheduled_run_timing.py
  python scripts/report_scheduled_run_timing.py --execution-id <uuid>
  python scripts/report_scheduled_run_timing.py --target-time 14:55 --days 3
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, time, timezone
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONN_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE = "workspace.synthetic_data.user_journey_table"


def _parse_ts(raw: Any) -> datetime | None:
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        s = str(raw).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _route_from_details(details: dict[str, Any] | None) -> str:
    if not details:
        return "sql"
    route = details.get("execution_route")
    if route:
        return str(route)
    meta = details.get("meta") if isinstance(details.get("meta"), dict) else {}
    if meta.get("execution_route"):
        return str(meta["execution_route"])
    ge_path = details.get("ge_api_path") or details.get("engine")
    if ge_path and "spark" in str(ge_path).lower():
        return "spark"
    return "sql"


def _find_run_by_time(runs: list[dict[str, Any]], target_hm: str) -> dict[str, Any] | None:
    try:
        hh, mm = target_hm.split(":")
        target = time(int(hh), int(mm))
    except Exception:
        return runs[0] if runs else None

    best: dict[str, Any] | None = None
    best_delta = 24 * 60
    for run in runs:
        ts = _parse_ts(run.get("execution_ts") or run.get("started_at"))
        if not ts:
            continue
        local = ts  # display UTC; user can pass --tz later
        delta_min = abs(local.hour * 60 + local.minute - (target.hour * 60 + target.minute))
        if delta_min < best_delta:
            best_delta = delta_min
            best = run
    return best


def _load_rules_for_run(repo, execution_id: str) -> list[dict[str, Any]]:
    run, rules = repo.get_run(execution_id)
    if not rules:
        fqn = repo._fqn("results", "rule_results")
        rows = repo.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE execution_id = ? ORDER BY rule_id",
            (execution_id,),
        )
        rules = []
        for row in rows:
            rec = repo._row_to_result_dict(row)
            rules.append(
                {
                    "rule_id": rec.get("rule_id"),
                    "expectation": rec.get("expectation"),
                    "status": rec.get("status"),
                    "execution_duration_ms": rec.get("execution_duration_ms"),
                    "details": rec.get("details_json") or {},
                }
            )
    else:
        # enrich with duration from rule_results table
        fqn = repo._fqn("results", "rule_results")
        rows = repo.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE execution_id = ?",
            (execution_id,),
        )
        dur_by_rule = {}
        exp_by_rule = {}
        for row in rows:
            rec = repo._row_to_result_dict(row)
            rid = rec.get("rule_id")
            if rid:
                dur_by_rule[rid] = rec.get("execution_duration_ms")
                exp_by_rule[rid] = rec.get("expectation")
        for r in rules:
            rid = r.get("rule_id")
            if rid and rid in dur_by_rule:
                r["execution_duration_ms"] = dur_by_rule[rid]
                if not r.get("expectation"):
                    r["expectation"] = exp_by_rule.get(rid)
    return rules


def main() -> int:
    parser = argparse.ArgumentParser(description="Scheduled run timing report")
    parser.add_argument("--connection-id", default=CONN_ID)
    parser.add_argument("--table", default=TABLE)
    parser.add_argument("--execution-id", default=None)
    parser.add_argument("--target-time", default="14:55", help="HH:MM to match nearest run (UTC)")
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()

    from app.providers.databricks.results_repository import DatabricksResultsRepository

    repo = DatabricksResultsRepository.for_connection(
        args.connection_id, "databricks", table_name=args.table
    )

    if args.execution_id:
        execution_id = args.execution_id
        run_row = repo.runtime.client.fetch_one(
            f"SELECT * FROM {repo._fqn('results', 'table_runs')} WHERE execution_id = ? LIMIT 1",
            (execution_id,),
        )
        if not run_row:
            print(f"No table_runs row for execution_id={execution_id}")
            return 1
    else:
        runs = repo.read_table_runs_last_n_days("databricks", args.table, days=args.days)
        if not runs:
            print(f"No table_runs in last {args.days} days for {args.table}")
            return 1
        picked = _find_run_by_time(runs, args.target_time)
        if not picked:
            print("No matching run found.")
            return 1
        execution_id = str(picked.get("execution_id"))
        run_row = repo.runtime.client.fetch_one(
            f"SELECT * FROM {repo._fqn('results', 'table_runs')} WHERE execution_id = ? LIMIT 1",
            (execution_id,),
        )

    from app.providers.databricks.results_repository import loads_json

    metadata = loads_json(run_row.get("metadata_json")) if run_row else {}
    perf = metadata.get("execution_performance") or metadata.get("performance_summary") or {}

    rules = _load_rules_for_run(repo, execution_id)

    print("=" * 72)
    print(f"Table:     {args.table}")
    print(f"Run ID:    {execution_id}")
    print(f"Started:   {run_row.get('started_at')}")
    print(f"Completed: {run_row.get('completed_at')}")
    wall_ms = float(run_row.get("execution_duration_ms") or 0)
    print(f"Wall time: {wall_ms/1000:.2f}s ({wall_ms:.0f} ms)")
    print(f"Rules:     {run_row.get('total_rules')} total | passed={run_row.get('passed_rules')} failed={run_row.get('failed_rules')}")
    print(f"DQ score:  {run_row.get('dq_score')}")
    if perf:
        print("-" * 72)
        print("Run performance summary (from metadata):")
        for k in (
            "execution_route",
            "engine_used",
            "total_execution_ms",
            "spark_session_ms",
            "dataframe_load_ms",
            "spark_rule_execution_ms",
            "sql_rule_execution_ms",
            "spark_execution_count",
            "spark_fallback_count",
            "prepare_ms",
            "rules_ms",
            "persist_ms",
            "table_routing_reason",
        ):
            if k in perf and perf[k] is not None:
                print(f"  {k}: {perf[k]}")

    print("-" * 72)
    print(f"{'rule_id':<36} {'route':<18} {'ms':>8}  {'status':<8} expectation")
    print("-" * 72)

    spark_ms = sql_ms = 0.0
    spark_n = sql_n = 0
    total_rule_ms = 0.0
    missing_dur = 0

    for r in sorted(rules, key=lambda x: str(x.get("rule_id") or "")):
        rid = str(r.get("rule_id") or "")[:36]
        details = r.get("details") or {}
        route = _route_from_details(details if isinstance(details, dict) else {})
        dur = r.get("execution_duration_ms")
        if dur is None and isinstance(details, dict):
            dur = details.get("execution_duration_ms")
        ms = float(dur or 0)
        if ms <= 0:
            missing_dur += 1
        else:
            total_rule_ms += ms
            if route.startswith("spark"):
                spark_ms += ms
                spark_n += 1
            else:
                sql_ms += ms
                sql_n += 1
        exp = str(r.get("expectation") or "")[:40]
        status = str(r.get("status") or "")
        print(f"{rid:<36} {route:<18} {ms:>8.1f}  {status:<8} {exp}")

    print("-" * 72)
    print(f"Per-rule timing sum: {total_rule_ms/1000:.2f}s ({len(rules)} rules, {missing_dur} without duration)")
    print(f"  Spark routes: {spark_n} rules, {spark_ms/1000:.2f}s")
    print(f"  SQL routes:   {sql_n} rules, {sql_ms/1000:.2f}s")
    print(f"  Wall vs sum:  {wall_ms/1000:.2f}s wall / {total_rule_ms/1000:.2f}s rules (overhead = prep+persist+parallelism)")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
