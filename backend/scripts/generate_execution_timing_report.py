"""Generate execution timing breakdown report (Task 3)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

OUTPUT_PATH = Path(__file__).resolve().parents[2] / "docs" / "benchmarks" / "execution_timing_report.json"


def _pct(part: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return round(part / total * 100.0, 2)


def build_timing_report(validation_path: Path) -> dict:
    payload = json.loads(validation_path.read_text(encoding="utf-8"))
    full = next((c for c in payload.get("checks", []) if c.get("name") == "full_table_async_persist"), None)
    single = next((c for c in payload.get("checks", []) if c.get("name") == "single_rule_correctness"), None)
    baseline = next((c for c in payload.get("checks", []) if c.get("name") == "baseline_comparison"), None)

    full_metrics = (full or {}).get("metrics") or {}
    single_metrics = (single or {}).get("metrics") or {}

    total_ms = float(full_metrics.get("total_execution_ms") or 0.0)
    wall_ms = float(full_metrics.get("wall_ms") or 0.0)
    config_load_ms = float(full_metrics.get("config_load_ms") or 0.0)
    prepare_ms = float(full_metrics.get("prepare_ms") or 0.0)
    rules_ms = float(full_metrics.get("rules_ms") or 0.0)
    persist_ms = float(full_metrics.get("persist_ms") or 0.0)
    background_persist_ms = float(full_metrics.get("background_persist_ms") or 0.0)
    api_overhead_ms = max(wall_ms - total_ms, 0.0)

    phases = {
        "config_loading_ms": config_load_ms,
        "prepare_batch_ms": prepare_ms,
        "rule_execution_ms": rules_ms,
        "api_persist_ms": persist_ms,
        "background_persist_ms": background_persist_ms,
        "api_overhead_ms": round(api_overhead_ms, 2),
        "warehouse_wait_estimate_ms": round(
            max(total_ms - config_load_ms - prepare_ms - rules_ms - persist_ms, 0.0),
            2,
        ),
    }
    measured = sum(v for k, v in phases.items() if k != "api_overhead_ms")
    breakdown = {
        phase: {"ms": ms, "pct_of_total_execution": _pct(ms, total_ms or wall_ms)}
        for phase, ms in phases.items()
    }

    bottlenecks: list[str] = []
    ranked = sorted(
        ((k, v["ms"]) for k, v in breakdown.items() if v["ms"] > 0),
        key=lambda item: item[1],
        reverse=True,
    )
    if ranked:
        top_name, top_ms = ranked[0]
        bottlenecks.append(f"Primary bottleneck: {top_name} ({top_ms:.0f} ms)")

    if background_persist_ms > rules_ms and background_persist_ms > 0:
        bottlenecks.append("Background Delta persistence exceeds rule execution time")
    if config_load_ms > 5000:
        bottlenecks.append("Config loading exceeds 5s — verify metadata cache warm path")
    if full_metrics.get("warehouse_connections_opened", 0) and full_metrics.get("warehouse_statements_executed", 0):
        stmts = int(full_metrics["warehouse_statements_executed"])
        conns = int(full_metrics["warehouse_connections_opened"])
        if conns > 0 and stmts / conns > 5:
            bottlenecks.append(f"High statements per connection ({stmts}/{conns}) — pooling may not be effective")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_validation": str(validation_path),
        "full_table": {
            "execution_id": full_metrics.get("execution_id"),
            "rule_count": full_metrics.get("rule_count"),
            "lifecycle_state": full_metrics.get("lifecycle_state"),
            "persist_status": full_metrics.get("persist_status"),
            "wall_ms": wall_ms,
            "total_execution_ms": total_ms,
            "warehouse_connections_opened": full_metrics.get("warehouse_connections_opened"),
            "warehouse_statements_executed": full_metrics.get("warehouse_statements_executed"),
        },
        "single_rule": single_metrics,
        "baseline_comparison": (baseline or {}).get("metrics"),
        "phase_breakdown": breakdown,
        "bottleneck_analysis": bottlenecks,
        "notes": [
            "total_execution_ms is API-side collector time; wall_ms includes async persist wait in validation script.",
            "api_persist_ms is near zero when DQ_PERSIST_ASYNC=true; see background_persist_ms for Delta write duration.",
        ],
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--validation",
        default=str(Path(__file__).resolve().parents[2] / "docs" / "performance_rollout_validation.json"),
    )
    args = parser.parse_args()
    validation_path = Path(args.validation)
    if not validation_path.exists():
        print(f"Validation file not found: {validation_path}")
        return 1
    report = build_timing_report(validation_path)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nWrote {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
