#!/usr/bin/env python3
"""
Benchmark DQ table execution and parse [DQ_METRICS] log lines.

Requires a running backend with live Databricks connection, OR invoke run_table_checks directly:

  cd backend
  python scripts/benchmark_table_execution.py \\
    --datasource databricks \\
    --table catalog.schema.table \\
    --connection-id <id> \\
    --iterations 3
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from pathlib import Path

# Allow running from backend/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
    )


class _MetricsLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if not msg.startswith("[DQ_METRICS]"):
            return
        payload = msg[len("[DQ_METRICS] ") :].strip()
        try:
            self.records.append(json.loads(payload))
        except json.JSONDecodeError:
            pass


def run_benchmark(
    *,
    datasource: str,
    table: str,
    connection_id: str,
    iterations: int,
    rules_subset: list[str] | None,
) -> list[dict]:
    from app.domain.models import DatasourceType
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.dq_runner import run_table_checks

    handler = _MetricsLogHandler()
    dq_logger = logging.getLogger("app.services.dq_runner")
    dq_logger.addHandler(handler)
    dq_logger.setLevel(logging.INFO)

    ds_enum = DatasourceType(datasource)
    metrics_rows: list[dict] = []

    try:
        for i in range(iterations):
            req = ExecutionRequest(
                table_name=table,
                datasource=ds_enum,
                run_mode=RunMode.full,
                connection_id=connection_id,
                rules_subset=rules_subset,
            )
            print(f"--- iteration {i + 1}/{iterations} ---")
            run_table_checks(req)
            if handler.records:
                metrics_rows.append(handler.records[-1])
    finally:
        dq_logger.removeHandler(handler)

    return metrics_rows


def _summarize(rows: list[dict]) -> dict:
    if not rows:
        return {}
    keys = [
        "total_ms",
        "prepare_ms",
        "rules_ms",
        "persist_ms",
        "describe_calls",
        "warehouse_sql_executes",
        "history_writes",
        "result_writes",
    ]
    out: dict[str, dict] = {}
    for key in keys:
        vals = [float(r[key]) for r in rows if key in r]
        if not vals:
            continue
        out[key] = {
            "min": min(vals),
            "max": max(vals),
            "mean": round(statistics.mean(vals), 2),
            "median": round(statistics.median(vals), 2),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark DQ table execution metrics")
    parser.add_argument("--datasource", default="databricks")
    parser.add_argument("--table", required=True)
    parser.add_argument("--connection-id", required=True)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--rules-subset", default="", help="Comma-separated rule_ids")
    parser.add_argument("--output", default="", help="Optional JSON output path")
    args = parser.parse_args()

    _configure_logging()
    rules_subset = [r.strip() for r in args.rules_subset.split(",") if r.strip()] or None

    rows = run_benchmark(
        datasource=args.datasource,
        table=args.table,
        connection_id=args.connection_id,
        iterations=max(1, args.iterations),
        rules_subset=rules_subset,
    )

    summary = _summarize(rows)
    report = {"iterations": rows, "summary": summary}
    text = json.dumps(report, indent=2)
    print(text)

    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"Wrote {args.output}")

    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
