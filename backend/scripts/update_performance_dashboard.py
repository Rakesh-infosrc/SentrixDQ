#!/usr/bin/env python3
"""Update docs/DQ_PERFORMANCE_DASHBOARD.md from benchmark JSON artifacts."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = REPO_ROOT / "docs" / "DQ_PERFORMANCE_DASHBOARD.md"

PHASE_COLUMNS = {
    0: "Baseline",
    1: "Phase 1",
    2: "Phase 2",
    3: "Phase 3",
    4: "Phase 4",
    5: "Phase 5",
    6: "Final",
}

METRIC_KEYS = [
    ("api_response_1_rule_p95_ms", "API Response Time (1 rule, p95 ms)"),
    ("api_response_5_rules_p95_ms", "API Response Time (5 rules, p95 ms)"),
    ("api_response_10_rules_p95_ms", "API Response Time (10 rules, p95 ms)"),
    ("rule_execution_10_rules_avg_ms", "Rule Execution Time (10 rules, avg ms)"),
    ("persistence_background_avg_ms", "Persistence Time (background, avg ms)"),
    ("persistence_pct_of_total", "Persistence % of total wall time"),
    ("config_load_cold_ms", "Config Load Time (cold / warm ms)"),
    ("crud_save_rule_p95_ms", "CRUD Latency — Save Rule (p95 ms)"),
    ("crud_save_config_p95_ms", "CRUD Latency — Save Config (p95 ms)"),
    ("sql_statements_10_rule_run", "SQL Statements (10-rule run)"),
    ("warehouse_connections_10_rule_run", "Warehouse Connections Opened (10-rule run)"),
    ("sql_round_trips_10_rule_run", "SQL Round Trips (10-rule run)"),
    ("connection_reuse_pct", "Connection Reuse %"),
    ("spark_sessions_per_run", "Spark Sessions Created (per run)"),
    ("throughput_p20_runs_per_min", "Throughput @ P=20 (runs / wall min)"),
    ("delta_conflicts_p20", "Delta Conflicts @ P=20"),
    ("memory_rss_mb", "Memory RSS (process, MB)"),
]


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_metrics(data: dict) -> dict[str, str | float | int]:
    """Normalize benchmark JSON into dashboard metric keys."""
    metrics = dict(data.get("dashboard_metrics") or {})
    if metrics:
        return metrics

    # Fallback: derive from production_validation shape
    cr = (data.get("concurrency_results") or [{}])[0]
    run = (cr.get("runs") or [{}])[0]
    return {
        "api_response_10_rules_p95_ms": run.get("total_execution_ms"),
        "rule_execution_10_rules_avg_ms": run.get("rules_ms"),
        "persistence_background_avg_ms": run.get("persist_ms"),
        "sql_statements_10_rule_run": run.get("delta_statements"),
        "memory_rss_mb": run.get("memory_mb"),
        "spark_sessions_per_run": 1 if run.get("spark_session_ms") else 0,
    }


def _ensure_dashboard_exists() -> None:
    if DASHBOARD.exists():
        return
    header = """# DQ Performance Dashboard

Living metrics table updated after each phase benchmark.

| Metric | Baseline | Phase 1 | Phase 2 | Phase 3 | Phase 4 | Phase 5 | Final |
|--------|----------|---------|---------|---------|---------|---------|-------|
"""
    rows = "\n".join(f"| {label} | | | | | | | |" for _, label in METRIC_KEYS)
    DASHBOARD.write_text(header + rows + "\n", encoding="utf-8")


def _update_row(content: str, label: str, phase: int, value: str) -> str:
    col_idx = phase + 1  # Metric | Baseline | Phase1 ...
    pattern = re.compile(
        rf"(\| {re.escape(label)} \|)([^\n]*)",
        re.MULTILINE,
    )

    def repl(match: re.Match[str]) -> str:
        parts = match.group(0).split("|")
        # parts[0]='', parts[1]=' label ', parts[2..8] columns
        while len(parts) < 10:
            parts.append(" ")
        parts[col_idx + 1] = f" {value} "
        return "|".join(parts)

    return pattern.sub(repl, content, count=1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", type=int, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args()

    _ensure_dashboard_exists()
    data = _load_json(args.input)
    metrics = _extract_metrics(data)
    content = DASHBOARD.read_text(encoding="utf-8")

    for key, label in METRIC_KEYS:
        if key in metrics and metrics[key] is not None:
            content = _update_row(content, label, args.phase, str(metrics[key]))

    note = args.note or f"Updated from {args.input.name} on {date.today().isoformat()}"
    if "## Phase notes" not in content:
        content += "\n## Phase notes\n"
    content += f"\n- **{PHASE_COLUMNS.get(args.phase, args.phase)}**: {note}\n"
    DASHBOARD.write_text(content, encoding="utf-8")
    print(f"Updated {DASHBOARD}")


if __name__ == "__main__":
    main()
