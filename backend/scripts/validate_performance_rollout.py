#!/usr/bin/env python3
"""Pre-production validation for performance optimization rollout."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONNECTION_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE_NAME = "workspace.synthetic_data.user_session_summary"
SINGLE_RULE_ID = "R-20"
BASELINE_PATH = Path(__file__).resolve().parents[2] / "docs" / "production_validation_post_bulk.json"
OUTPUT_PATH = Path(__file__).resolve().parents[2] / "docs" / "performance_rollout_validation.json"


@dataclass
class CheckResult:
    name: str
    status: str  # passed | failed | warning
    detail: str = ""
    metrics: dict = field(default_factory=dict)


@dataclass
class ValidationSummary:
    started_at: str
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def overall(self) -> str:
        if any(c.status == "failed" for c in self.checks):
            return "failed"
        if any(c.status == "warning" for c in self.checks):
            return "passed_with_warnings"
        return "passed"


def _configure_env() -> None:
    os.environ.setdefault("DQ_SPARK_EXECUTION_ENABLED", "true")
    os.environ.setdefault("DQ_PERSIST_ASYNC", "true")
    os.environ.setdefault("DQ_SQL_POOL_ENABLED", "true")
    os.environ.setdefault("DQ_SQL_MERGE_ENABLED", "true")
    os.environ.setdefault("DQ_METADATA_CACHE_ENABLED", "true")
    os.environ.setdefault("DQ_PARTIAL_RULE_SYNC", "true")
    from app.core.config import get_settings

    get_settings.cache_clear()


def _count_persisted_artifacts(execution_id: str, connection_id: str, table_name: str) -> dict[str, int]:
    from app.providers.databricks.results_repository import DatabricksResultsRepository
    from app.providers.databricks.sql_client import quote_identifier

    repo = DatabricksResultsRepository.for_connection(connection_id, "databricks", table_name=table_name)
    client = repo.runtime.client
    counts: dict[str, int] = {}
    for table, col in (
        ("rule_results", "execution_id"),
        ("execution_events", "run_id"),
        ("table_runs", "run_id"),
    ):
        fqn = repo._fqn("results", table)
        rows = client.fetch_all(
            f"SELECT COUNT(*) AS cnt FROM {fqn} WHERE {quote_identifier(col)} = ?",
            (execution_id,),
        )
        counts[table] = int((rows[0] or {}).get("cnt") or 0)
    return counts


def _wait_lifecycle_completed(execution_id: str, connection_id: str, table_name: str, *, timeout_s: float = 180.0) -> dict | None:
    from app.providers.databricks.results_repository import DatabricksResultsRepository
    from app.providers.databricks.delta_store import loads_json
    from app.providers.databricks.sql_client import quote_identifier

    repo = DatabricksResultsRepository.for_connection(connection_id, "databricks", table_name=table_name)
    fqn = repo._fqn("results", "table_runs")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        row = repo.runtime.client.fetch_one(
            f"SELECT {quote_identifier('metadata_json')}, {quote_identifier('document_json')} "
            f"FROM {fqn} WHERE {quote_identifier('run_id')} = ? LIMIT 1",
            (execution_id,),
        )
        if row:
            meta = loads_json(row.get("metadata_json"))
            doc = loads_json(row.get("document_json"))
            state = meta.get("execution_lifecycle_state") or doc.get("execution_lifecycle_state")
            if state in ("COMPLETED", "FAILED"):
                return {
                    "execution_lifecycle_state": state,
                    "persist_status": meta.get("persist_status") or doc.get("persist_status"),
                    "background_persist_ms": meta.get("background_persist_ms") or doc.get("background_persist_ms"),
                    "metadata": meta,
                }
        time.sleep(2.0)
    return None


def _run_single_rule(connection_id: str, table_name: str, rule_id: str) -> CheckResult:
    from app.domain.models import DatasourceType
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.dq_runner import run_table_checks

    t0 = time.perf_counter()
    try:
        req = ExecutionRequest(
            table_name=table_name,
            datasource=DatasourceType.databricks,
            connection_id=connection_id,
            run_mode=RunMode.manual,
            rules_subset=[rule_id],
        )
        result = run_table_checks(req)
        wall_ms = round((time.perf_counter() - t0) * 1000, 2)
        if len(result.rule_results) != 1:
            return CheckResult(
                "single_rule_correctness",
                "failed",
                f"Expected 1 rule result, got {len(result.rule_results)}",
            )
        rr = result.rule_results[0]
        if rr.rule_id != rule_id:
            return CheckResult("single_rule_correctness", "failed", f"Wrong rule_id: {rr.rule_id}")
        status = str(rr.status).replace("RuleStatus.", "")
        if status not in ("PASS", "FAIL", "ERROR", "SKIPPED"):
            return CheckResult("single_rule_correctness", "failed", f"Unexpected status: {status}")
        return CheckResult(
            "single_rule_correctness",
            "passed",
            f"rule={rule_id} status={status} unexpected={rr.unexpected_count} total={rr.total_count}",
            metrics={
                "wall_ms": wall_ms,
                "total_execution_ms": result.execution_performance.total_execution_ms if result.execution_performance else None,
                "execution_id": str(result.execution_id),
            },
        )
    except Exception as exc:
        return CheckResult("single_rule_correctness", "failed", str(exc)[:500])


def _run_full_table(connection_id: str, table_name: str) -> CheckResult:
    from app.domain.models import DatasourceType
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.dq_runner import run_table_checks

    handler = _create_metrics_handler()
    logger = logging.getLogger("app.services.dq_runner")
    logger.addHandler(handler)
    t0 = time.perf_counter()
    try:
        req = ExecutionRequest(
            table_name=table_name,
            datasource=DatasourceType.databricks,
            connection_id=connection_id,
            run_mode=RunMode.manual,
        )
        result = run_table_checks(req)
        wall_ms = round((time.perf_counter() - t0) * 1000, 2)
        exec_id = str(result.execution_id)
        expected_rules = len(result.rule_results)
        lifecycle = _wait_lifecycle_completed(exec_id, connection_id, table_name)
        counts = _count_persisted_artifacts(exec_id, connection_id, table_name)
        dup_check = repo_count_vs_expected(counts, expected_rules, exec_id, connection_id, table_name)
        perf = result.execution_performance
        metrics = {
            "wall_ms": wall_ms,
            "total_execution_ms": perf.total_execution_ms if perf else None,
            "rules_ms": perf.rules_ms if perf else (handler.payload.get("rules_ms") if handler.payload else None),
            "persist_ms": perf.persist_ms if perf else (handler.payload.get("persist_ms") if handler.payload else None),
            "config_load_ms": perf.config_load_ms if perf else (handler.payload.get("config_load_ms") if handler.payload else None),
            "prepare_ms": perf.prepare_ms if perf else (handler.payload.get("prepare_ms") if handler.payload else None),
            "warehouse_connections_opened": (
                perf.warehouse_connections_opened if perf else (handler.payload.get("warehouse_connections_opened") if handler.payload else None)
            ),
            "warehouse_statements_executed": (
                perf.warehouse_statements_executed if perf else (handler.payload.get("warehouse_statements_executed") if handler.payload else None)
            ),
            "background_persist_ms": lifecycle.get("background_persist_ms") if lifecycle else None,
            "execution_id": exec_id,
            "rule_count": expected_rules,
            "lifecycle_state": lifecycle.get("execution_lifecycle_state") if lifecycle else None,
            "persist_status": lifecycle.get("persist_status") if lifecycle else result.persist_status,
            "persisted_counts": counts,
            "dup_ok": dup_check["ok"],
        }
        status = "passed" if lifecycle and lifecycle.get("execution_lifecycle_state") == "COMPLETED" and dup_check["ok"] else "failed"
        detail = (
            f"rules={expected_rules} lifecycle={lifecycle.get('execution_lifecycle_state') if lifecycle else None} "
            f"rule_results={counts.get('rule_results')} events={counts.get('execution_events')} "
            f"dup_ok={dup_check['ok']}"
        )
        if dup_check.get("detail"):
            detail += f" ({dup_check['detail']})"
        return CheckResult("full_table_async_persist", status, detail, metrics=metrics)
    except Exception as exc:
        return CheckResult("full_table_async_persist", "failed", str(exc)[:500])
    finally:
        logger.removeHandler(handler)


def repo_count_vs_expected(counts: dict[str, int], expected_rules: int, execution_id: str, connection_id: str, table_name: str) -> dict:
    rr = counts.get("rule_results", 0)
    ok = rr == expected_rules
    detail = ""
    if rr > expected_rules:
        detail = f"duplicate rule_results: {rr} > {expected_rules}"
        ok = False
    elif rr < expected_rules:
        detail = f"missing rule_results: {rr} < {expected_rules}"
        ok = False
    return {"ok": ok, "detail": detail}


class _MetricsLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.payload: dict | None = None

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if msg.startswith("[DQ_METRICS]"):
            try:
                self.payload = json.loads(msg[len("[DQ_METRICS] ") :].strip())
            except json.JSONDecodeError:
                pass


def _create_metrics_handler() -> _MetricsLogHandler:
    return _MetricsLogHandler()


def _run_parallel(connection_id: str, table_name: str, parallelism: int) -> CheckResult:
    from app.domain.models import DatasourceType
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.dq_runner import run_table_checks

    def _one(idx: int) -> dict:
        t0 = time.perf_counter()
        req = ExecutionRequest(
            table_name=table_name,
            datasource=DatasourceType.databricks,
            connection_id=connection_id,
            run_mode=RunMode.manual,
        )
        result = run_table_checks(req)
        return {
            "index": idx,
            "wall_ms": round((time.perf_counter() - t0) * 1000, 2),
            "total_ms": result.execution_performance.total_execution_ms if result.execution_performance else None,
            "execution_id": str(result.execution_id),
            "rules": len(result.rule_results),
            "status": "ok",
        }

    t0 = time.perf_counter()
    runs: list[dict] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=parallelism) as pool:
        futs = [pool.submit(_one, i) for i in range(parallelism)]
        for fut in as_completed(futs):
            try:
                runs.append(fut.result())
            except Exception as exc:
                errors.append(str(exc)[:200])

    wall_ms = round((time.perf_counter() - t0) * 1000, 2)
    avg_total = round(sum(r["total_ms"] or 0 for r in runs) / max(len(runs), 1), 2)
    status = "passed" if len(runs) == parallelism and not errors else "failed"
    return CheckResult(
        f"parallel_p{parallelism}",
        status,
        f"success={len(runs)}/{parallelism} wall_ms={wall_ms} avg_total_ms={avg_total}"
        + (f" errors={errors}" if errors else ""),
        metrics={"wall_ms": wall_ms, "avg_total_ms": avg_total, "runs": runs},
    )


def _crud_checks(connection_id: str, table_name: str) -> list[CheckResult]:
    from app.domain.models import DatasourceType, RuleConfig
    from app.services.config_store import load_table_config, save_table_config

    results: list[CheckResult] = []
    cfg = load_table_config(DatasourceType.databricks, table_name, connection_id=connection_id)
    if cfg is None:
        return [CheckResult("crud_load_config", "failed", "No table config")]

    results.append(CheckResult("crud_load_config", "passed", f"rules={len(cfg.rules)}"))

    test_rule_id = f"VAL-{uuid4().hex[:8]}"
    test_rule = RuleConfig(
        rule_id=test_rule_id,
        expectation="expect_column_values_to_not_be_null",
        column="USER_ID",
        severity="LOW",
        enabled=False,
        lifecycle_status="DRAFT",
    )
    try:
        t0 = time.perf_counter()
        new_cfg = cfg.model_copy(update={"rules": [*cfg.rules, test_rule]})
        save_table_config(new_cfg)
        save_ms = round((time.perf_counter() - t0) * 1000, 2)
        reloaded = load_table_config(DatasourceType.databricks, table_name, connection_id=connection_id)
        found = any(r.rule_id == test_rule_id for r in (reloaded.rules if reloaded else []))
        results.append(
            CheckResult(
                "crud_save_rule",
                "passed" if found else "failed",
                f"save_ms={save_ms} found={found}",
                metrics={"save_ms": save_ms},
            )
        )

        # delete test rule
        t1 = time.perf_counter()
        trimmed = [r for r in new_cfg.rules if r.rule_id != test_rule_id]
        save_table_config(new_cfg.model_copy(update={"rules": trimmed}))
        del_ms = round((time.perf_counter() - t1) * 1000, 2)
        reloaded2 = load_table_config(DatasourceType.databricks, table_name, connection_id=connection_id)
        gone = not any(r.rule_id == test_rule_id for r in (reloaded2.rules if reloaded2 else []))
        results.append(
            CheckResult(
                "crud_delete_rule",
                "passed" if gone else "failed",
                f"delete_ms={del_ms} gone={gone}",
                metrics={"delete_ms": del_ms},
            )
        )
    except Exception as exc:
        results.append(CheckResult("crud_save_rule", "failed", str(exc)[:500]))

    return results


def _baseline_comparison(checks: list[CheckResult]) -> CheckResult:
    if not BASELINE_PATH.exists():
        return CheckResult("baseline_comparison", "warning", f"Baseline not found: {BASELINE_PATH}")

    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    base_run = (baseline.get("concurrency_results") or [{}])[0].get("runs") or [{}]
    base = base_run[0] if base_run else {}
    base_total = base.get("total_execution_ms")
    base_delta = base.get("delta_statements")

    full = next((c for c in checks if c.name == "full_table_async_persist"), None)
    if not full or not full.metrics:
        return CheckResult("baseline_comparison", "warning", "No full table metrics to compare")

    new_total = full.metrics.get("total_execution_ms")
    new_delta = full.metrics.get("warehouse_statements_executed")
    improvements: list[str] = []
    if base_total and new_total:
        pct = round((base_total - new_total) / base_total * 100, 1)
        improvements.append(f"total_ms {base_total}->{new_total} ({pct:+.1f}%)")
    if base_delta and new_delta:
        improvements.append(f"delta_stmts {base_delta}->{new_delta}")

    # Async: persist_ms should be ~0 in API path when DQ_PERSIST_ASYNC=true
    persist = full.metrics.get("persist_ms")
    if persist is not None and persist < 1000:
        improvements.append(f"API persist_ms={persist} (async path)")

    return CheckResult(
        "baseline_comparison",
        "passed",
        "; ".join(improvements) if improvements else "Compared to post-bulk baseline",
        metrics={"baseline_total_ms": base_total, "new_total_ms": new_total},
    )


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--connection-id", default=CONNECTION_ID)
    parser.add_argument("--table", default=TABLE_NAME)
    parser.add_argument("--skip-parallel", action="store_true")
    parser.add_argument("--parallelism", default="5,10")
    args = parser.parse_args()

    _configure_env()
    summary = ValidationSummary(started_at=datetime.now(timezone.utc).isoformat())

    print("=== 1/5 Single rule correctness ===")
    summary.checks.append(_run_single_rule(args.connection_id, args.table, SINGLE_RULE_ID))
    print(summary.checks[-1])

    print("=== 2/5 Full table + async persist integrity ===")
    summary.checks.append(_run_full_table(args.connection_id, args.table))
    print(summary.checks[-1])

    if not args.skip_parallel:
        for p in [int(x) for x in args.parallelism.split(",") if x.strip()]:
            print(f"=== 3/5 Parallel P={p} ===")
            summary.checks.append(_run_parallel(args.connection_id, args.table, p))
            print(summary.checks[-1])

    print("=== 4/5 CRUD ===")
    summary.checks.extend(_crud_checks(args.connection_id, args.table))
    for c in summary.checks[-2:]:
        print(c)

    print("=== 5/5 Baseline comparison ===")
    summary.checks.append(_baseline_comparison(summary.checks))
    print(summary.checks[-1])

    payload = {
        "started_at": summary.started_at,
        "overall": summary.overall,
        "checks": [asdict(c) for c in summary.checks],
    }
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nOverall: {summary.overall}")
    print(f"Wrote {OUTPUT_PATH}")
    return 0 if summary.overall != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
