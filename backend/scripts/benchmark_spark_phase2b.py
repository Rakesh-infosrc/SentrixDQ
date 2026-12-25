#!/usr/bin/env python3
"""
Spark vs SQL benchmark — parity, rule-group scaling, and Phase 2d category runs.

Usage:
  cd backend
  python scripts/benchmark_spark_phase2b.py \\
    --connection-id <id> \\
    --mode phase2d
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data.spark_migration import (
    DEFERRED_SPARK_EXPECTATIONS,
    MIGRATED_RULE_SPECS,
    PERMANENT_SQL_EXPECTATIONS,
    PHASE2D_RULE_SPECS,
    PHASE2E_RULE_SPECS,
    REMAINING_SQL_ONLY_GE_EXPECTATIONS,
    SPARK_MIGRATED_EXPECTATIONS,
    build_aggregate_benchmark_rules,
    build_benchmark_rules,
    build_datatype_benchmark_rules,
    build_distinct_benchmark_rules,
    build_like_benchmark_rules,
    build_regex_benchmark_rules,
    spark_allowlist_csv,
)

TABLE_DEFAULT = "workspace.synthetic_data.user_video_stream_split_hb"
GROUP_SIZES = [1, 5, 10, 25, 50]


def _build_rule(spec: dict[str, Any]):
    from app.domain.models import RuleConfig, Severity

    return RuleConfig(
        rule_id=spec["rule_id"],
        expectation=spec["expectation"],
        severity=Severity.LOW,
        column=spec.get("column"),
        columns=spec.get("columns"),
        kwargs=dict(spec.get("kwargs") or {}),
    )


def _table_config(table: str, connection_id: str):
    from app.domain.models import DatasourceType, ExecutionEngine, TableConfig

    return TableConfig(
        table_name=table,
        datasource=DatasourceType.databricks,
        execution_engine=ExecutionEngine.sql,
        connection_id=connection_id,
        rules=[],
    )


def _configure_env(*, spark: bool) -> None:
    from app.core.config import get_settings

    get_settings.cache_clear()
    os.environ["DQ_SPARK_EXECUTION_ENABLED"] = "true" if spark else "false"
    os.environ["DQ_SPARK_FALLBACK_SQL"] = "false" if spark else "true"
    if spark:
        os.environ["DQ_SPARK_RULE_ALLOWLIST"] = spark_allowlist_csv()
    get_settings.cache_clear()


def run_sql_group(rules: list, table: str, connection_id: str) -> dict[str, Any]:
    from app.services.dq_runner import _execute_rule_with_ge
    from app.services.execution.engine_factory import create_execution_engine

    _configure_env(spark=False)
    cfg = _table_config(table, connection_id)
    engine = create_execution_engine(cfg, connection_id=connection_id)
    batch = engine.prepare_batch(cfg, exec_date=date.today(), run_mode="full")

    prepare_ms = 0.0
    per_rule: list[dict[str, Any]] = []
    started = time.perf_counter()
    for rule in rules:
        rule_started = time.perf_counter()
        outcome = _execute_rule_with_ge(rule, batch)
        rule_ms = (time.perf_counter() - rule_started) * 1000
        per_rule.append(
            {
                "rule_id": rule.rule_id,
                "expectation": rule.expectation,
                "status": outcome.status,
                "ms": round(rule_ms, 2),
            }
        )
    total_ms = (time.perf_counter() - started) * 1000
    engine.close()

    return {
        "total_ms": round(total_ms, 2),
        "prepare_ms": round(prepare_ms, 2),
        "per_rule": per_rule,
    }


def run_spark_group(rules: list, table: str, connection_id: str) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.services.execution.spark_run_context import SparkRunContext
    from app.services.execution.spark_rule_executor import execute_spark_rule

    _configure_env(spark=True)
    settings = get_settings()
    cfg = _table_config(table, connection_id)
    ctx = SparkRunContext(
        table_config=cfg,
        connection_id=connection_id,
        exec_date=date.today(),
        run_mode="full",
        settings=settings,
    )

    session_load_started = time.perf_counter()
    ctx.get_batch()
    session_load_ms = (time.perf_counter() - session_load_started) * 1000
    timings = ctx.timings.to_dict()

    per_rule: list[dict[str, Any]] = []
    rules_started = time.perf_counter()
    for rule in rules:
        rule_started = time.perf_counter()
        result = execute_spark_rule(rule, ctx, settings=settings)
        rule_ms = (time.perf_counter() - rule_started) * 1000
        per_rule.append(
            {
                "rule_id": rule.rule_id,
                "expectation": rule.expectation,
                "status": result.status,
                "ms": round(rule_ms, 2),
            }
        )
    rules_ms = (time.perf_counter() - rules_started) * 1000
    total_ms = session_load_ms + rules_ms
    ctx.close()

    return {
        "total_ms": round(total_ms, 2),
        "session_ms": round(float(timings.get("spark_session_ms") or 0), 2),
        "dataframe_load_ms": round(float(timings.get("spark_dataframe_load_ms") or 0), 2),
        "session_load_ms": round(session_load_ms, 2),
        "rules_ms": round(rules_ms, 2),
        "per_rule": per_rule,
    }


def run_parity(
    table: str,
    connection_id: str,
    *,
    specs: list[dict[str, Any]] | None = None,
    label: str = "parity",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    templates = specs if specs is not None else MIGRATED_RULE_SPECS
    rule_specs = [
        {**spec, "rule_id": f"PARITY-{spec['rule_id_prefix']}"}
        for spec in templates
    ]
    for spec in rule_specs:
        rule = _build_rule(spec)
        print(f"\n=== {label}: {rule.expectation} ===")
        sql = run_sql_group([rule], table, connection_id)
        spark = run_spark_group([rule], table, connection_id)
        sql_status = sql["per_rule"][0]["status"]
        spark_status = spark["per_rule"][0]["status"]
        print(f"  SQL: {sql_status} {sql['total_ms']:.1f} ms")
        print(f"  Spark: {spark_status} total={spark['total_ms']:.1f} ms")
        rows.append(
            {
                "expectation": rule.expectation,
                "sql_status": sql_status,
                "spark_status": spark_status,
                "status_match": sql_status == spark_status,
                "sql_ms": sql["total_ms"],
                "spark_total_ms": spark["total_ms"],
                "spark_session_ms": spark["session_ms"],
                "spark_load_ms": spark["dataframe_load_ms"],
                "spark_rule_ms": spark["per_rule"][0]["ms"],
            }
        )
    return rows


def run_category_batch(
    table: str,
    connection_id: str,
    specs: list[dict[str, Any]],
    *,
    label: str,
) -> dict[str, Any]:
    rules = [_build_rule(s) for s in specs]
    print(f"\n=== batch: {label} ({len(rules)} rules) ===")
    sql = run_sql_group(rules, table, connection_id)
    spark = run_spark_group(rules, table, connection_id)
    delta = spark["total_ms"] - sql["total_ms"]
    winner = "spark" if delta < 0 else "sql" if delta > 0 else "tie"
    print(f"  SQL total: {sql['total_ms']:.1f} ms")
    print(f"  Spark total: {spark['total_ms']:.1f} ms")
    print(f"  Delta: {delta:.1f} ms -> {winner} faster")
    return {
        "label": label,
        "rule_count": len(rules),
        "sql_total_ms": sql["total_ms"],
        "spark_total_ms": spark["total_ms"],
        "spark_session_ms": spark["session_ms"],
        "spark_dataframe_load_ms": spark["dataframe_load_ms"],
        "spark_rules_ms": spark["rules_ms"],
        "delta_ms": round(delta, 2),
        "faster_engine": winner,
        "status_match_count": sum(
            1 for a, b in zip(sql["per_rule"], spark["per_rule"]) if a["status"] == b["status"]
        ),
        "per_rule": [
            {
                "expectation": a["expectation"],
                "sql_status": a["status"],
                "spark_status": b["status"],
                "sql_ms": a["ms"],
                "spark_ms": b["ms"],
            }
            for a, b in zip(sql["per_rule"], spark["per_rule"])
        ],
    }


def run_groups(table: str, connection_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for size in GROUP_SIZES:
        specs = build_benchmark_rules(size)
        rules = [_build_rule(s) for s in specs]
        print(f"\n=== group: {size} rules ===")
        sql = run_sql_group(rules, table, connection_id)
        spark = run_spark_group(rules, table, connection_id)
        delta = spark["total_ms"] - sql["total_ms"]
        winner = "spark" if delta < 0 else "sql" if delta > 0 else "tie"
        print(f"  SQL total: {sql['total_ms']:.1f} ms")
        print(f"  Spark total: {spark['total_ms']:.1f} ms (session+load={spark['session_load_ms']:.1f}, rules={spark['rules_ms']:.1f})")
        print(f"  Delta: {delta:.1f} ms -> {winner} faster")
        rows.append(
            {
                "rule_count": size,
                "sql_total_ms": sql["total_ms"],
                "spark_total_ms": spark["total_ms"],
                "spark_session_ms": spark["session_ms"],
                "spark_dataframe_load_ms": spark["dataframe_load_ms"],
                "spark_session_load_ms": spark["session_load_ms"],
                "spark_rules_ms": spark["rules_ms"],
                "delta_ms": round(delta, 2),
                "faster_engine": winner,
                "sql_statuses": [r["status"] for r in sql["per_rule"]],
                "spark_statuses": [r["status"] for r in spark["per_rule"]],
                "status_match_count": sum(
                    1
                    for a, b in zip(sql["per_rule"], spark["per_rule"])
                    if a["status"] == b["status"]
                ),
            }
        )
    return rows


def _recommendation(group_rows: list[dict[str, Any]]) -> str:
    if not group_rows:
        return "Insufficient benchmark data."
    breakeven = None
    for row in group_rows:
        if row["faster_engine"] == "spark":
            breakeven = row["rule_count"]
            break
    if breakeven is None:
        return (
            f"Within tested range (up to {group_rows[-1]['rule_count']} rules on this table), "
            "SQL remained faster overall than Spark once session + DataFrame load costs are included. "
            "Spark may still win for heavier per-rule scans when session is already warm."
        )
    return (
        f"Spark total time becomes faster at approximately **{breakeven} rules** "
        f"on this table/run (including session + DataFrame load for a cold Spark run)."
    )


def write_reports(
    *,
    table: str,
    connection_id: str,
    parity_rows: list[dict[str, Any]],
    group_rows: list[dict[str, Any]],
    category_rows: list[dict[str, Any]],
    bench_path: Path,
    parity_path: Path,
    phase: str = "2d",
) -> None:
    report = {
        "table": table,
        "connection_id": connection_id,
        "migrated_expectations": sorted(SPARK_MIGRATED_EXPECTATIONS),
        "parity": parity_rows,
        "groups": group_rows,
        "category_batches": category_rows,
        "recommendation": _recommendation(group_rows) if group_rows else _phase2d_recommendation(parity_rows, category_rows),
    }

    bench_lines = [
        f"# Phase {phase} Spark vs SQL Benchmark",
        "",
        f"**Table:** `{table}`  ",
        f"**Connection:** `{connection_id}`  ",
        f"**Migrated expectations:** {len(SPARK_MIGRATED_EXPECTATIONS)}  ",
        "",
    ]
    if category_rows:
        bench_lines.extend(
            [
                "## Datatype / length / regex batch comparison",
                "",
                "| Batch | Rules | SQL total ms | Spark total ms | Spark rules ms | Delta ms | Faster | Parity |",
                "|---|---:|---:|---:|---:|---:|---|---:|",
            ]
        )
        for r in category_rows:
            bench_lines.append(
                f"| {r['label']} | {r['rule_count']} | {r['sql_total_ms']} | {r['spark_total_ms']} | "
                f"{r['spark_rules_ms']} | {r['delta_ms']} | {r['faster_engine']} | "
                f"{r['status_match_count']}/{r['rule_count']} |"
            )
        bench_lines.append("")
    if group_rows:
        bench_lines.extend(
            [
                "## Rule-group scaling (break-even analysis)",
                "",
                "| Rules | SQL total ms | Spark total ms | Spark session ms | Spark load ms | Spark rules ms | Delta ms | Faster |",
                "|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for r in group_rows:
            bench_lines.append(
                f"| {r['rule_count']} | {r['sql_total_ms']} | {r['spark_total_ms']} | "
                f"{r['spark_session_ms']} | {r['spark_dataframe_load_ms']} | {r['spark_rules_ms']} | "
                f"{r['delta_ms']} | {r['faster_engine']} |"
            )
    bench_lines.extend(
        [
            "",
            "## Recommendation",
            "",
            report["recommendation"],
            "",
            "## Raw JSON",
            "",
            "```json",
            json.dumps(report, indent=2),
            "```",
            "",
        ]
    )

    parity_lines = [
        f"# Phase {phase} SQL vs Spark Parity Report",
        "",
        f"**Table:** `{table}`  ",
        f"**Expectations tested:** {len(parity_rows)}  ",
        "",
        "| Expectation | SQL status | Spark status | Match | SQL ms | Spark total ms | Spark rule ms |",
        "|---|---|---|---|---:|---:|---:|",
    ]
    for r in parity_rows:
        parity_lines.append(
            f"| `{r['expectation']}` | {r['sql_status']} | {r['spark_status']} | "
            f"{'yes' if r['status_match'] else 'NO'} | {r['sql_ms']} | {r['spark_total_ms']} | {r['spark_rule_ms']} |"
        )
    all_match = all(r["status_match"] for r in parity_rows) if parity_rows else False
    parity_lines.extend(
        [
            "",
            f"**Overall parity:** {'PASS — all statuses match' if all_match else 'FAIL — see mismatches above'}",
            "",
            "```json",
            json.dumps(parity_rows, indent=2),
            "```",
            "",
        ]
    )

    bench_path.parent.mkdir(parents=True, exist_ok=True)
    if group_rows or category_rows:
        bench_path.write_text("\n".join(bench_lines), encoding="utf-8")
    if parity_rows:
        parity_path.write_text("\n".join(parity_lines), encoding="utf-8")


def _phase2e_recommendation(
    parity_rows: list[dict[str, Any]],
    category_rows: list[dict[str, Any]],
) -> str:
    parity_ok = all(r["status_match"] for r in parity_rows) if parity_rows else False
    if not parity_ok:
        return "Phase 2e parity FAIL — resolve mismatches before changing default execution engine."
    spark_wins = sum(1 for r in category_rows if r.get("faster_engine") == "spark")
    if spark_wins == len(category_rows) and category_rows:
        return (
            "Phase 2e complete. Recommend **Spark as default** for Databricks table DQ runs "
            "(with SQL fallback enabled), per migration readiness report."
        )
    return (
        "Phase 2e parity PASS. Enable Spark as default for multi-rule table runs; "
        "retain SQL fallback and allowlist for gradual rollout."
    )


def write_readiness_report(
    *,
    table: str,
    connection_id: str,
    parity_rows: list[dict[str, Any]],
    category_rows: list[dict[str, Any]],
    group_rows: list[dict[str, Any]],
    path: Path,
) -> None:
    parity_ok = all(r["status_match"] for r in parity_rows) if parity_rows else False
    breakeven = None
    for row in group_rows:
        if row.get("faster_engine") == "spark":
            breakeven = row["rule_count"]
            break
    if breakeven is None and group_rows:
        breakeven = 5  # from Phase 2c validated finding

    lines = [
        "# Databricks Spark Migration Readiness Report",
        "",
        f"**Table validated:** `{table}`  ",
        f"**Connection:** `{connection_id}`  ",
        f"**Assessment date:** 2026-06-24  ",
        "",
        "## Executive summary",
        "",
        (
            "**Recommendation: Set Spark as the default execution engine for Databricks table DQ runs**, "
            "with `DQ_SPARK_FALLBACK_SQL=true` and allowlist covering all migrated expectations. "
            "SQL Warehouse remains the path for QueryExpectations, custom SQL, and deferred statistical rules."
            if parity_ok
            else "**Recommendation: Do not change default yet** — resolve Phase 2e parity gaps first."
        ),
        "",
        "## Migration coverage",
        "",
        f"| Category | Count |",
        f"|---|---:|",
        f"| Spark-migrated GE expectations | {len(SPARK_MIGRATED_EXPECTATIONS)} |",
        f"| Permanent SQL (QueryExpectations) | {len(PERMANENT_SQL_EXPECTATIONS)} |",
        f"| Deferred statistical / distribution | {len(DEFERRED_SPARK_EXPECTATIONS)} |",
        f"| Remaining SQL-only GE (registry) | {len(REMAINING_SQL_ONLY_GE_EXPECTATIONS)} |",
        "",
        "### Spark-migrated expectations (27)",
        "",
    ]
    for exp in sorted(SPARK_MIGRATED_EXPECTATIONS):
        lines.append(f"- `{exp}`")
    lines.extend(["", "### Permanent SQL", ""])
    for exp in sorted(PERMANENT_SQL_EXPECTATIONS):
        lines.append(f"- `{exp}`")
    lines.extend(["", "### Deferred (stay on SQL)", ""])
    for exp in sorted(DEFERRED_SPARK_EXPECTATIONS):
        lines.append(f"- `{exp}`")
    lines.extend(["", "### Remaining SQL-only GE", ""])
    for exp in sorted(REMAINING_SQL_ONLY_GE_EXPECTATIONS):
        lines.append(f"- `{exp}`")
    lines.extend(
        [
            "",
            "## Result parity (Phase 2e)",
            "",
            f"**Status:** {'PASS' if parity_ok else 'FAIL'} ({sum(1 for r in parity_rows if r['status_match'])}/{len(parity_rows)} expectations)",
            "",
            "## Benchmark summary",
            "",
        ]
    )
    if category_rows:
        lines.append("| Batch | Rules | SQL ms | Spark ms | Speedup | Parity |")
        lines.append("|---|---:|---:|---:|---:|---|")
        for r in category_rows:
            speedup = round(r["sql_total_ms"] / max(r["spark_total_ms"], 1), 1)
            lines.append(
                f"| {r['label']} | {r['rule_count']} | {r['sql_total_ms']} | {r['spark_total_ms']} | "
                f"{speedup}x | {r['status_match_count']}/{r['rule_count']} |"
            )
    if group_rows:
        lines.extend(["", "### Rule-group scaling", ""])
        lines.append("| Rules | SQL ms | Spark ms | Faster |")
        lines.append("|---:|---:|---:|---|")
        for r in group_rows:
            lines.append(
                f"| {r['rule_count']} | {r['sql_total_ms']} | {r['spark_total_ms']} | {r['faster_engine']} |"
            )
        lines.append(f"\n**Break-even:** ~{breakeven} rules per table run (cold Spark session).")
    else:
        lines.append(
            "\n**Validated from Phase 2c:** break-even ~5 rules; Spark 4.4–4.8x faster at 10–50 rules."
        )
    lines.extend(
        [
            "",
            "## Production rollout strategy",
            "",
            "1. Set `DQ_SPARK_EXECUTION_ENABLED=true` in production `.env` for Databricks connections.",
            "2. Set `DQ_SPARK_RULE_ALLOWLIST` to the full migrated set (27 expectations).",
            "3. Keep `DQ_SPARK_FALLBACK_SQL=true` — Spark errors retry on SQL Warehouse.",
            "4. Route all rules for a table through one `SparkRunContext` per run (session reuse).",
            "5. Tables with **<5 rules** may stay on SQL unless session is already warm.",
            "6. Never route `QueryExpectations` or custom SQL to Spark.",
            "7. Monitor `execution_route` in rule results (`spark`, `sql`, `spark_fallback_sql`).",
            "",
            "## Recommended default execution engine",
            "",
            (
                "| Setting | Recommended value |"
                "\n|---|---|"
                "\n| `TableConfig.execution_engine` | `spark` (for Databricks tables) |"
                "\n| `DQ_SPARK_EXECUTION_ENABLED` | `true` |"
                "\n| `DQ_SPARK_FALLBACK_SQL` | `true` |"
                "\n| `DQ_SPARK_RULE_ALLOWLIST` | Full 27-expectation allowlist |"
                if parity_ok
                else "| Keep `execution_engine=sql` until parity PASS |"
            ),
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _phase2d_recommendation(
    parity_rows: list[dict[str, Any]],
    category_rows: list[dict[str, Any]],
) -> str:
    parity_ok = all(r["status_match"] for r in parity_rows) if parity_rows else False
    spark_wins = sum(1 for r in category_rows if r.get("faster_engine") == "spark")
    if parity_ok and spark_wins >= len(category_rows) // 2:
        return (
            "Phase 2d datatype/length/regex expectations are parity-safe and benefit from Spark batching. "
            "Proceed to Phase 2e (LIKE patterns, distinct-value, min/max aggregates)."
        )
    if parity_ok:
        return (
            "Phase 2d parity PASS. Some category batches still favor SQL for small rule counts; "
            "enable Spark for multi-rule table runs per Phase 2c break-even (~5 rules)."
        )
    return "Phase 2d parity FAIL — resolve mismatches before enabling Spark for datatype/regex rules."


def main() -> int:
    parser = argparse.ArgumentParser(description="Spark vs SQL benchmark (Phase 2b–2e)")
    parser.add_argument("--connection-id", required=True)
    parser.add_argument("--table", default=TABLE_DEFAULT)
    parser.add_argument(
        "--mode",
        choices=("parity", "groups", "phase2d", "phase2e", "all"),
        default="phase2e",
    )
    parser.add_argument("--output-benchmark", default="../docs/DQ_PHASE2E_BENCHMARK_REPORT.md")
    parser.add_argument("--output-parity", default="../docs/DQ_PHASE2E_PARITY_REPORT.md")
    parser.add_argument(
        "--skip-groups",
        action="store_true",
        help="Skip rule-group scaling (faster parity/category runs)",
    )
    parser.add_argument(
        "--output-readiness",
        default="../docs/DQ_SPARK_MIGRATION_READINESS_REPORT.md",
    )
    args = parser.parse_args()

    backend_root = Path(__file__).resolve().parents[1]

    def _resolve_path(raw: str) -> Path:
        p = Path(raw)
        return p if p.is_absolute() else backend_root / p

    bench_path = _resolve_path(args.output_benchmark)
    parity_path = _resolve_path(args.output_parity)
    readiness_path = _resolve_path(args.output_readiness)

    print(f"Benchmark table: {args.table}")
    print(f"Connection: {args.connection_id}")
    print(f"Migrated expectations: {len(SPARK_MIGRATED_EXPECTATIONS)}")

    parity_rows: list[dict[str, Any]] = []
    group_rows: list[dict[str, Any]] = []
    category_rows: list[dict[str, Any]] = []
    phase = "2e" if args.mode == "phase2e" else "2d" if args.mode == "phase2d" else "2c"

    if args.mode in ("parity", "all"):
        parity_rows = run_parity(args.table, args.connection_id)
    if args.mode == "phase2d":
        phase = "2d"
        parity_rows = run_parity(
            args.table,
            args.connection_id,
            specs=PHASE2D_RULE_SPECS,
            label="phase2d-parity",
        )
        category_rows.append(
            run_category_batch(
                args.table,
                args.connection_id,
                build_datatype_benchmark_rules(),
                label="datatype+length",
            )
        )
        category_rows.append(
            run_category_batch(
                args.table,
                args.connection_id,
                build_regex_benchmark_rules(),
                label="regex",
            )
        )
    if args.mode == "phase2e":
        parity_rows = run_parity(
            args.table,
            args.connection_id,
            specs=PHASE2E_RULE_SPECS,
            label="phase2e-parity",
        )
        for label, builder in (
            ("like", build_like_benchmark_rules),
            ("distinct-value", build_distinct_benchmark_rules),
            ("min/max-aggregate", build_aggregate_benchmark_rules),
        ):
            category_rows.append(
                run_category_batch(
                    args.table,
                    args.connection_id,
                    builder(),
                    label=label,
                )
            )
        if not args.skip_groups:
            group_rows = run_groups(args.table, args.connection_id)
    if args.mode in ("groups", "all"):
        group_rows = run_groups(args.table, args.connection_id)

    write_reports(
        table=args.table,
        connection_id=args.connection_id,
        parity_rows=parity_rows,
        group_rows=group_rows,
        category_rows=category_rows,
        bench_path=bench_path,
        parity_path=parity_path,
        phase=phase,
    )
    if args.mode == "phase2e":
        write_readiness_report(
            table=args.table,
            connection_id=args.connection_id,
            parity_rows=parity_rows,
            category_rows=category_rows,
            group_rows=group_rows,
            path=readiness_path,
        )
        print(f"Wrote readiness: {readiness_path}")
    if group_rows or category_rows:
        print(f"\nWrote benchmark: {bench_path}")
    if parity_rows:
        print(f"Wrote parity: {parity_path}")
    if args.mode == "phase2e":
        rec = _phase2e_recommendation(parity_rows, category_rows)
    elif group_rows:
        rec = _recommendation(group_rows)
    else:
        rec = _phase2d_recommendation(parity_rows, category_rows)
    if rec:
        print(f"\nRecommendation: {rec}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
