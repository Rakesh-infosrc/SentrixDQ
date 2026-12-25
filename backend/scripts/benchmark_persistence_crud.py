#!/usr/bin/env python3
"""CRUD micro-benchmarks for control-plane persistence (Phase 0+)."""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = max(0, int(len(s) * 0.95) - 1)
    return round(s[idx], 2)


def _timed(fn, *, iterations: int = 5) -> dict:
    samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return {
        "p95_ms": _p95(samples),
        "avg_ms": round(sum(samples) / len(samples), 2),
        "samples_ms": [round(v, 2) for v in samples],
    }


def run_benchmark(connection_id: str, table_name: str, *, iterations: int) -> dict:
    from app.domain.models import DatasourceType, RuleConfig, TableConfig
    from app.providers.databricks.warehouse_telemetry import WarehouseTelemetry
    from app.services.config_store import load_table_config, save_table_config

    ds = DatasourceType.databricks
    cfg = load_table_config(ds, table_name, connection_id=connection_id)
    if cfg is None:
        raise RuntimeError(f"No config for {table_name}")

    results: dict = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "connection_id": connection_id,
        "table_name": table_name,
        "iterations": iterations,
    }

    WarehouseTelemetry.reset_global()
    save_rule = _timed(
        lambda: save_table_config(cfg),
        iterations=iterations,
    )
    results["save_config"] = save_rule

    rule_id = f"bench-{uuid4().hex[:8]}"
    new_rule = RuleConfig(
        rule_id=rule_id,
        expectation="expect_column_values_to_not_be_null",
        column="id",
        enabled=True,
    )
    cfg_with_rule = cfg.model_copy(update={"rules": [*cfg.rules, new_rule]})

    WarehouseTelemetry.reset_global()
    results["save_rule"] = _timed(
        lambda: save_table_config(cfg_with_rule),
        iterations=iterations,
    )

    wh = WarehouseTelemetry.global_snapshot()
    results["warehouse_telemetry"] = {
        "connections_opened": wh.connections_opened,
        "statements_executed": wh.statements_executed,
        "connection_reuse_ratio": wh.connection_reuse_ratio,
    }
    results["dashboard_metrics"] = {
        "crud_save_config_p95_ms": save_rule["p95_ms"],
        "crud_save_rule_p95_ms": results["save_rule"]["p95_ms"],
        "connection_reuse_pct": round(wh.connection_reuse_ratio * 100, 1),
    }
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--connection-id", required=True)
    parser.add_argument("--table", default="dq_catalog.dq_schema.user_session_summary")
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    out = args.output or (
        REPO_ROOT / "docs" / "benchmarks" / f"crud_{datetime.now(timezone.utc).date().isoformat()}.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = run_benchmark(args.connection_id, args.table, iterations=args.iterations)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
