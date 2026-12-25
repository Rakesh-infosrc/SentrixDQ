#!/usr/bin/env python3
"""
Production validation harness for Spark execution rollout.

Runs end-to-end table executions (direct runner + optional HTTP API), concurrent
load tests at 1/5/10/20 parallelism, and UI-equivalent API surface checks.

Usage:
  cd backend
  python scripts/production_validation.py \\
    --connection-id c4fce040-f105-40dd-ab85-7eee34d4fe09 \\
    --table workspace.synthetic_data.user_video_stream_split_hb \\
    --enable-spark \\
    --concurrency 1,5,10,20 \\
    --output-dir ../docs
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABLE_DEFAULT = "workspace.synthetic_data.user_session_summary"
CONNECTION_DEFAULT = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
BASELINE_REPORT = Path(__file__).resolve().parents[2] / "docs" / "production_validation_baseline_pre_bulk.json"
PERSISTENCE_BASELINE_LABEL = "pre_bulk_persist (2026-06-25)"


@dataclass
class DeltaTelemetrySnapshot:
    delta_statements: int = 0
    delta_writes: int = 0
    delta_conflicts: int = 0

    def merge(self, other: "DeltaTelemetrySnapshot") -> None:
        self.delta_statements += other.delta_statements
        self.delta_writes += other.delta_writes
        self.delta_conflicts += other.delta_conflicts


class _ThreadLocalTelemetry:
    def __init__(self) -> None:
        self._local = threading.local()

    def _snap(self) -> DeltaTelemetrySnapshot:
        if not hasattr(self._local, "snap"):
            self._local.snap = DeltaTelemetrySnapshot()
        return self._local.snap

    def reset(self) -> None:
        self._local.snap = DeltaTelemetrySnapshot()

    def snapshot(self) -> DeltaTelemetrySnapshot:
        s = self._snap()
        return DeltaTelemetrySnapshot(
            delta_statements=s.delta_statements,
            delta_writes=s.delta_writes,
            delta_conflicts=s.delta_conflicts,
        )


_DELTA_TELEMETRY = _ThreadLocalTelemetry()
_ORIGINAL_EXECUTE = None


def _is_delta_write(statement: str) -> bool:
    upper = statement.upper().lstrip()
    return upper.startswith(("INSERT INTO", "DELETE FROM", "MERGE INTO", "UPDATE "))


@contextmanager
def delta_telemetry_context() -> Iterator[None]:
    """Count Delta SQL statements and concurrent-write conflicts per thread."""
    global _ORIGINAL_EXECUTE
    from app.providers.databricks import sql_client as sql_mod

    _DELTA_TELEMETRY.reset()
    if _ORIGINAL_EXECUTE is None:
        _ORIGINAL_EXECUTE = sql_mod.DatabricksSqlClient.execute

    def _patched_execute(self, statement: str, parameters=None) -> None:  # type: ignore[no-untyped-def]
        snap = _DELTA_TELEMETRY._snap()
        snap.delta_statements += 1
        if _is_delta_write(statement):
            snap.delta_writes += 1
        try:
            return _ORIGINAL_EXECUTE(self, statement, parameters)
        except Exception as exc:
            msg = str(exc).upper()
            if "DELTA_CONCURRENT" in msg or "CONCURRENT_APPEND" in msg or "CONCURRENT_WRITE" in msg:
                snap.delta_conflicts += 1
            raise

    sql_mod.DatabricksSqlClient.execute = _patched_execute  # type: ignore[method-assign]
    try:
        yield
    finally:
        sql_mod.DatabricksSqlClient.execute = _ORIGINAL_EXECUTE  # type: ignore[method-assign]


class _MetricsLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.payload: dict[str, Any] | None = None

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if not msg.startswith("[DQ_METRICS]"):
            return
        raw = msg[len("[DQ_METRICS] ") :].strip()
        try:
            self.payload = json.loads(raw)
        except json.JSONDecodeError:
            pass


def _resource_snapshot() -> dict[str, float | None]:
    try:
        import psutil

        proc = psutil.Process()
        mem = proc.memory_info().rss / (1024 * 1024)
        cpu = proc.cpu_percent(interval=0.1)
        return {"cpu_percent": round(cpu, 2), "memory_mb": round(mem, 2)}
    except Exception:
        return {"cpu_percent": None, "memory_mb": None}

TABLE_DEFAULT = "workspace.synthetic_data.user_session_summary"
CONNECTION_DEFAULT = "c4fce040-f105-40dd-ab85-7eee34d4fe09"


@dataclass
class RunRecord:
    run_index: int
    execution_id: str | None
    status: str
    execution_route: str | None = None
    spark_session_ms: float | None = None
    dataframe_load_ms: float | None = None
    spark_rule_execution_ms: float | None = None
    sql_rule_execution_ms: float | None = None
    spark_fallback_count: int | None = None
    total_execution_ms: float | None = None
    rule_count: int | None = None
    engine_used: str | None = None
    estimated_speedup: float | None = None
    error: str | None = None
    wall_ms: float | None = None
    prepare_ms: float | None = None
    rules_ms: float | None = None
    persist_ms: float | None = None
    history_writes: int | None = None
    result_writes: int | None = None
    delta_statements: int | None = None
    delta_writes: int | None = None
    delta_conflicts: int | None = None
    cpu_percent: float | None = None
    memory_mb: float | None = None
    bulk_persist_enabled: bool | None = None


@dataclass
class ConcurrencyResult:
    parallelism: int
    runs: list[RunRecord] = field(default_factory=list)
    wall_ms: float = 0.0
    session_count_before: int = 0
    session_count_after: int = 0

    @property
    def success_count(self) -> int:
        return sum(1 for r in self.runs if r.status == "ok")

    @property
    def avg_total_ms(self) -> float | None:
        vals = [r.total_execution_ms for r in self.runs if r.total_execution_ms is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    @property
    def avg_persist_ms(self) -> float | None:
        vals = [r.persist_ms for r in self.runs if r.persist_ms is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    @property
    def total_delta_conflicts(self) -> int:
        return sum(r.delta_conflicts or 0 for r in self.runs)

    @property
    def avg_delta_statements(self) -> float | None:
        vals = [r.delta_statements for r in self.runs if r.delta_statements is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    @property
    def avg_delta_writes(self) -> float | None:
        vals = [r.delta_writes for r in self.runs if r.delta_writes is not None]
        return round(sum(vals) / len(vals), 2) if vals else None


@dataclass
class UiCheck:
    name: str
    status: str
    detail: str = ""


@dataclass
class ValidationReport:
    started_at: str
    connection_id: str
    table_name: str
    spark_enabled: bool
    bulk_persist_enabled: bool = True
    concurrency_results: list[ConcurrencyResult] = field(default_factory=list)
    ui_checks: list[UiCheck] = field(default_factory=list)
    baseline_label: str = PERSISTENCE_BASELINE_LABEL

    @property
    def overall(self) -> str:
        if not self.concurrency_passed:
            return "failed"
        failed = [c for c in self.ui_checks if c.status == "failed"]
        if failed:
            return "passed_with_warnings"
        return "passed"

    @property
    def concurrency_passed(self) -> bool:
        return all(r.success_count == r.parallelism for r in self.concurrency_results)


def _configure_spark(enabled: bool) -> None:
    from app.core.config import get_settings
    from app.data.spark_migration import spark_allowlist_csv

    os.environ["DQ_SPARK_EXECUTION_ENABLED"] = "true" if enabled else "false"
    os.environ["DQ_SPARK_AUTO_ROUTING_ENABLED"] = "true"
    os.environ["DQ_SPARK_AUTO_ROUTING_MIN_RULES"] = "5"
    os.environ["DQ_SPARK_FALLBACK_SQL"] = "true"
    os.environ["DQ_BULK_PERSIST_ENABLED"] = "true"
    if enabled:
        os.environ["DQ_SPARK_RULE_ALLOWLIST"] = spark_allowlist_csv()
    get_settings.cache_clear()


def _run_table_once(
    *,
    connection_id: str,
    table_name: str,
    run_index: int,
) -> RunRecord:
    from app.core.config import get_settings
    from app.domain.models import DatasourceType
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.dq_runner import run_table_checks

    started = time.perf_counter()
    record = RunRecord(run_index=run_index, execution_id=None, status="pending")
    record.bulk_persist_enabled = bool(getattr(get_settings(), "dq_bulk_persist_enabled", True))

    handler = _MetricsLogHandler()
    dq_logger = logging.getLogger("app.services.dq_runner")
    dq_logger.addHandler(handler)
    dq_logger.setLevel(logging.INFO)

    try:
        with delta_telemetry_context():
            req = ExecutionRequest(
                table_name=table_name,
                datasource=DatasourceType.databricks,
                connection_id=connection_id,
                run_mode=RunMode.manual,
            )
            result = run_table_checks(req)
        perf = result.execution_performance
        record.execution_id = str(result.execution_id)
        record.status = "ok"
        record.wall_ms = round((time.perf_counter() - started) * 1000, 2)
        if perf is not None:
            record.execution_route = perf.execution_route
            record.spark_session_ms = perf.spark_session_ms
            record.dataframe_load_ms = perf.dataframe_load_ms
            record.spark_rule_execution_ms = perf.spark_rule_execution_ms
            record.sql_rule_execution_ms = perf.sql_rule_execution_ms
            record.spark_fallback_count = perf.spark_fallback_count
            record.total_execution_ms = perf.total_execution_ms
            record.rule_count = perf.rule_count
            record.engine_used = perf.engine_used
            record.estimated_speedup = perf.estimated_speedup
        if handler.payload:
            record.prepare_ms = handler.payload.get("prepare_ms")
            record.rules_ms = handler.payload.get("rules_ms")
            record.persist_ms = handler.payload.get("persist_ms")
            record.history_writes = handler.payload.get("history_writes")
            record.result_writes = handler.payload.get("result_writes")
        telem = _DELTA_TELEMETRY.snapshot()
        record.delta_statements = telem.delta_statements
        record.delta_writes = telem.delta_writes
        record.delta_conflicts = telem.delta_conflicts
        resources_after = _resource_snapshot()
        record.cpu_percent = resources_after.get("cpu_percent")
        record.memory_mb = resources_after.get("memory_mb")
    except Exception as exc:
        record.status = "error"
        record.error = str(exc)[:500]
        record.wall_ms = round((time.perf_counter() - started) * 1000, 2)
        telem = _DELTA_TELEMETRY.snapshot()
        record.delta_statements = telem.delta_statements
        record.delta_writes = telem.delta_writes
        record.delta_conflicts = telem.delta_conflicts
        if "DELTA_CONCURRENT" in str(exc).upper():
            record.delta_conflicts = (record.delta_conflicts or 0) + 1
    finally:
        dq_logger.removeHandler(handler)

    return record


def _run_concurrency(
    *,
    connection_id: str,
    table_name: str,
    parallelism: int,
) -> ConcurrencyResult:
    from app.services.databricks.connect_session import get_connect_session_manager

    manager = get_connect_session_manager()
    before = manager.session_count()
    started = time.perf_counter()
    runs: list[RunRecord] = []

    with ThreadPoolExecutor(max_workers=parallelism) as pool:
        futures = [
            pool.submit(
                _run_table_once,
                connection_id=connection_id,
                table_name=table_name,
                run_index=i,
            )
            for i in range(parallelism)
        ]
        for fut in as_completed(futures):
            runs.append(fut.result())

    runs.sort(key=lambda r: r.run_index)
    after = manager.session_count()
    return ConcurrencyResult(
        parallelism=parallelism,
        runs=runs,
        wall_ms=round((time.perf_counter() - started) * 1000, 2),
        session_count_before=before,
        session_count_after=after,
    )


def _ui_api_checks(
    *,
    connection_id: str,
    table_name: str,
    last_execution_id: str | None,
) -> list[UiCheck]:
    checks: list[UiCheck] = []
    from app.core.config import get_settings
    from app.domain.models import DatasourceType
    from app.services.dq_runner import load_table_config

    settings = get_settings()

    # Dashboard / summaries
    try:
        from app.services.platform.store_factory import get_results_store

        store = get_results_store()
        if hasattr(store, "read_last_n_days"):
            rows = store.read_last_n_days(
                settings.environment.value,
                "databricks",
                table_name,
                days=7,
            )
            checks.append(UiCheck("dashboard_results_history", "passed", f"{len(rows)} recent runs"))
        else:
            checks.append(UiCheck("dashboard_results_history", "skipped", "store has no read_last_n_days"))
    except Exception as exc:
        detail = str(exc)[:200]
        status = "skipped" if "DATABRICKS_HOST" in detail else "failed"
        checks.append(UiCheck("dashboard_results_history", status, detail))

    # Rule results / execution summary path
    try:
        cfg = load_table_config(DatasourceType.databricks, table_name, connection_id=connection_id)
        rule_count = len(cfg.rules) if cfg else 0
        checks.append(UiCheck("rule_results_config", "passed" if rule_count > 0 else "failed", f"{rule_count} rules"))
    except Exception as exc:
        checks.append(UiCheck("rule_results_config", "failed", str(exc)[:200]))

    # Execution history
    try:
        from app.services.history_store import fetch_table_history

        history = fetch_table_history(
            table_name,
            connection_id=connection_id,
            limit=20,
            datasource="databricks",
        )
        checks.append(UiCheck("execution_history", "passed", f"{len(history)} entries"))
    except Exception as exc:
        checks.append(UiCheck("execution_history", "failed", str(exc)[:200]))

    # Scheduler registry
    try:
        from app.services.platform.store_factory import get_config_store

        item = get_config_store().get_table_config(
            settings.environment.value,
            "databricks",
            table_name,
            connection_id=connection_id,
        )
        sched = (item or {}).get("config_json", {}).get("schedule") if item else None
        checks.append(
            UiCheck(
                "scheduler_config",
                "passed" if item else "failed",
                "schedule present" if sched else "no schedule (manual-only ok)",
            )
        )
    except Exception as exc:
        checks.append(UiCheck("scheduler_config", "failed", str(exc)[:200]))

    # Alerts engine import
    try:
        import app.services.alert_engine as alert_engine  # noqa: F401

        checks.append(UiCheck("alerts_module", "passed", getattr(alert_engine, "__name__", "alert_engine")))
    except Exception as exc:
        checks.append(UiCheck("alerts_module", "failed", str(exc)[:200]))

    # Exports / results run API shape
    if last_execution_id:
        try:
            from app.core.config import get_settings

            if (get_settings().platform or "").lower() == "databricks":
                from app.services.results.rule_results_store import fetch_latest_table_results

                recs = fetch_latest_table_results(
                    "databricks", table_name, connection_id=connection_id, days=1
                )
                match = [r for r in recs if str(r.execution_id) == last_execution_id]
                checks.append(
                    UiCheck(
                        "exports_run_metadata",
                        "passed" if match else "failed",
                        f"delta rule_results rows={len(match)} for execution_id",
                    )
                )
            else:
                from app.services.results_store import get_run

                run_row, rule_rows = get_run(last_execution_id)
                if run_row:
                    meta = run_row.get("metadata") or {}
                    has_perf = "execution_performance" in meta
                    checks.append(
                        UiCheck(
                            "exports_run_metadata",
                            "passed" if rule_rows else "failed",
                            f"{len(rule_rows)} rule rows, perf={'yes' if has_perf else 'no'}",
                        )
                    )
                else:
                    checks.append(UiCheck("exports_run_metadata", "failed", "run not found"))
        except Exception as exc:
            checks.append(UiCheck("exports_run_metadata", "failed", str(exc)[:200]))

    # Spark health
    try:
        from app.services.databricks.connect_session import get_connect_session_manager

        mgr = get_connect_session_manager()
        checks.append(
            UiCheck(
                "spark_session_cache",
                "passed",
                f"cached_sessions={mgr.session_count()}",
            )
        )
    except Exception as exc:
        checks.append(UiCheck("spark_session_cache", "failed", str(exc)[:200]))

    return checks


def _load_baseline() -> dict[str, Any] | None:
    if not BASELINE_REPORT.exists():
        return None
    try:
        return json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    except Exception:
        return None


def _baseline_row(baseline: dict[str, Any] | None, parallelism: int) -> dict[str, Any] | None:
    if not baseline:
        return None
    for cr in baseline.get("concurrency_results") or []:
        if int(cr.get("parallelism", 0)) == parallelism:
            return cr
    return None


def _pct_change(before: float | None, after: float | None) -> str:
    if before is None or after is None or before == 0:
        return "—"
    delta = ((after - before) / before) * 100
    sign = "+" if delta > 0 else ""
    return f"{sign}{delta:.1f}%"


def _write_persistence_benchmark(report: ValidationReport, output_dir: Path) -> None:
    baseline = _load_baseline()
    out_path = output_dir / "DQ_PERSISTENCE_BENCHMARK_REPORT.md"
    archive_path = output_dir / "production_validation_post_bulk.json"
    archive_path.write_text(
        json.dumps(
            {
                "started_at": report.started_at,
                "bulk_persist_enabled": report.bulk_persist_enabled,
                "concurrency_results": [
                    {
                        "parallelism": cr.parallelism,
                        "wall_ms": cr.wall_ms,
                        "success_count": cr.success_count,
                        "avg_total_ms": cr.avg_total_ms,
                        "avg_persist_ms": cr.avg_persist_ms,
                        "avg_delta_statements": cr.avg_delta_statements,
                        "avg_delta_writes": cr.avg_delta_writes,
                        "total_delta_conflicts": cr.total_delta_conflicts,
                        "session_count_before": cr.session_count_before,
                        "session_count_after": cr.session_count_after,
                        "runs": [asdict(r) for r in cr.runs],
                    }
                    for cr in report.concurrency_results
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    total_conflicts = sum(cr.total_delta_conflicts for cr in report.concurrency_results)
    lines = [
        "# DQ Persistence Benchmark — Phase 1 (ExecutionBundle + Bulk Persist)",
        "",
        f"- **Run date:** {report.started_at}",
        f"- **Table:** `{report.table_name}`",
        f"- **Connection:** `{report.connection_id}`",
        f"- **Bulk persist:** `{report.bulk_persist_enabled}` (`DQ_BULK_PERSIST_ENABLED`)",
        f"- **Baseline:** {report.baseline_label}",
        f"- **Total Delta conflicts (all waves):** {total_conflicts}",
        "",
        "## Before vs after summary",
        "",
        "| Parallelism | Metric | Before (pre-bulk) | After (Phase 1) | Change |",
        "|-------------|--------|-------------------|-----------------|--------|",
    ]

    for cr in report.concurrency_results:
        b = _baseline_row(baseline, cr.parallelism)
        b_avg_total = b.get("avg_total_ms") if b else None
        b_wall = b.get("wall_ms") if b else None
        spark_after = next(
            (r.spark_session_ms for r in cr.runs if (r.spark_session_ms or 0) > 100),
            cr.runs[0].spark_session_ms if cr.runs else None,
        )
        b_runs = (b or {}).get("runs") or []
        spark_before = next(
            (r.get("spark_session_ms") for r in b_runs if (r.get("spark_session_ms") or 0) > 100),
            b_runs[0].get("spark_session_ms") if b_runs else None,
        )
        lines.extend(
            [
                f"| {cr.parallelism} | Avg total execution (ms) | {b_avg_total or '—'} | {cr.avg_total_ms or '—'} | {_pct_change(b_avg_total, cr.avg_total_ms)} |",
                f"| {cr.parallelism} | Wall time (ms) | {b_wall or '—'} | {cr.wall_ms} | {_pct_change(b_wall, cr.wall_ms)} |",
                f"| {cr.parallelism} | Avg persist (ms) | — (not captured) | {cr.avg_persist_ms or '—'} | — |",
                f"| {cr.parallelism} | Avg Delta statements | ~{6 * (cr.runs[0].rule_count or 6) * 2}+ (est. per-rule) | {cr.avg_delta_statements or '—'} | — |",
                f"| {cr.parallelism} | Avg Delta writes | ~{6 * (cr.runs[0].rule_count or 6) * 2}+ (est.) | {cr.avg_delta_writes or '—'} | — |",
                f"| {cr.parallelism} | Delta conflicts | observed at P=20 | {cr.total_delta_conflicts} | — |",
                f"| {cr.parallelism} | Spark session cold (ms) | {spark_before or '—'} | {spark_after or '—'} | — |",
                f"| {cr.parallelism} | Sessions after | {b.get('session_count_after') if b else '—'} | {cr.session_count_after} | — |",
            ]
        )

    lines.extend(
        [
            "",
            "## Per-run persistence detail (Phase 1)",
            "",
        ]
    )
    for cr in report.concurrency_results:
        lines.append(f"### Parallelism {cr.parallelism}")
        lines.append("")
        lines.append(
            "| Run | Total ms | Rules ms | Persist ms | Δ stmts | Δ writes | Δ conflicts | CPU % | Mem MB |"
        )
        lines.append("|-----|----------|----------|------------|---------|----------|-------------|-------|--------|")
        for r in cr.runs:
            lines.append(
                f"| {r.run_index} | {r.total_execution_ms or '-'} | {r.rules_ms or '-'} | {r.persist_ms or '-'} | "
                f"{r.delta_statements or '-'} | {r.delta_writes or '-'} | {r.delta_conflicts or 0} | "
                f"{r.cpu_percent or '-'} | {r.memory_mb or '-'} |"
            )
        lines.append("")

    # Recommendation
    lines.extend(["## Phase 2 recommendation", ""])
    p20 = next((cr for cr in report.concurrency_results if cr.parallelism == 20), None)
    p20_conflicts = p20.total_delta_conflicts if p20 else 0
    p20_success = p20.success_count == 20 if p20 else False
    if p20_success and p20_conflicts == 0:
        lines.append(
            "**Stop here — do not implement Phase 2 persistence queue yet.** "
            "All 20 concurrent runs completed with zero measured Delta conflicts. "
            "Phase 1 bulk persistence appears sufficient for this workload."
        )
    elif p20_success and p20_conflicts > 0:
        lines.append(
            f"**Consider Phase 2 (per-connection persistence queue).** "
            f"At parallelism 20, {p20_conflicts} Delta conflict(s) were observed despite bulk persistence. "
            "A per-connection write serializer would reduce remaining `DELTA_CONCURRENT_*` errors on shared tables."
        )
    else:
        lines.append(
            "**Investigate failures before Phase 2.** "
            "Concurrent runs did not all succeed; resolve execution errors first, then re-run validation."
        )

    lines.extend(
        [
            "",
            "## Methodology",
            "",
            "- Harness: `backend/scripts/production_validation.py --enable-spark --concurrency 1,5,10,20`",
            "- Phase 1 flag: `DQ_BULK_PERSIST_ENABLED=true`",
            "- Delta telemetry: patched `DatabricksSqlClient.execute` counts statements/writes/conflicts per run",
            "- Persistence timing: `[DQ_METRICS]` log `persist_ms` / `rules_ms`",
            "- CPU/memory: process-level snapshot via `psutil` when installed",
            "",
            f"Raw JSON (post-bulk): `{archive_path.name}`",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {out_path}")
    print(f"Wrote {archive_path}")


def _write_report(report: ValidationReport, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "production_validation_report.json"
    md_path = output_dir / "DQ_PRODUCTION_VALIDATION_REPORT.md"

    payload = {
        "started_at": report.started_at,
        "connection_id": report.connection_id,
        "table_name": report.table_name,
        "spark_enabled": report.spark_enabled,
        "bulk_persist_enabled": report.bulk_persist_enabled,
        "baseline_label": report.baseline_label,
        "overall": report.overall,
        "ui_checks": [asdict(c) for c in report.ui_checks],
        "concurrency_results": [
            {
                "parallelism": cr.parallelism,
                "wall_ms": cr.wall_ms,
                "success_count": cr.success_count,
                "avg_total_ms": cr.avg_total_ms,
                "avg_persist_ms": cr.avg_persist_ms,
                "avg_delta_statements": cr.avg_delta_statements,
                "avg_delta_writes": cr.avg_delta_writes,
                "total_delta_conflicts": cr.total_delta_conflicts,
                "session_count_before": cr.session_count_before,
                "session_count_after": cr.session_count_after,
                "runs": [asdict(r) for r in cr.runs],
            }
            for cr in report.concurrency_results
        ],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# DQ Spark Production Validation Report",
        "",
        f"- **Started:** {report.started_at}",
        f"- **Table:** `{report.table_name}`",
        f"- **Connection:** `{report.connection_id}`",
        f"- **Spark enabled:** {report.spark_enabled}",
        f"- **Bulk persist:** {report.bulk_persist_enabled}",
        f"- **Overall:** `{report.overall}`",
        "",
        "## UI-equivalent API checks",
        "",
        "| Check | Status | Detail |",
        "|-------|--------|--------|",
    ]
    for check in report.ui_checks:
        lines.append(f"| {check.name} | {check.status} | {check.detail} |")

    lines.extend(["", "## Concurrent execution tests", ""])
    for cr in report.concurrency_results:
        lines.append(f"### Parallelism: {cr.parallelism}")
        lines.append("")
        lines.append(f"- Success: {cr.success_count}/{cr.parallelism}")
        lines.append(f"- Wall time: {cr.wall_ms} ms")
        lines.append(f"- Avg run total: {cr.avg_total_ms} ms")
        lines.append(f"- Avg persist: {cr.avg_persist_ms} ms")
        lines.append(f"- Avg Delta statements/writes: {cr.avg_delta_statements} / {cr.avg_delta_writes}")
        lines.append(f"- Delta conflicts: {cr.total_delta_conflicts}")
        lines.append(f"- Sessions before/after: {cr.session_count_before} / {cr.session_count_after}")
        lines.append("")
        lines.append("| Run | Route | Total ms | Spark session | DF load | Spark rules | Fallbacks | Speedup |")
        lines.append("|-----|-------|----------|---------------|---------|-------------|-----------|---------|")
        for r in cr.runs:
            lines.append(
                f"| {r.run_index} | {r.execution_route or '-'} | {r.total_execution_ms or '-'} | "
                f"{r.spark_session_ms or '-'} | {r.dataframe_load_ms or '-'} | "
                f"{r.spark_rule_execution_ms or '-'} | {r.spark_fallback_count or 0} | "
                f"{r.estimated_speedup or '-'} |"
            )
        lines.append("")

    lines.extend([
        "## Manual UI checklist",
        "",
        "Complete in the browser after this script passes:",
        "",
        "- [ ] **Dashboard** — Governance Hub shows updated score after table run",
        "- [ ] **Rule Results** — Execution tab reflects latest PASS/FAIL per rule",
        "- [ ] **Execution History** — History tab lists the run with durations",
        "- [ ] **Scheduler** — Scheduled trigger completes (if enabled for table)",
        "- [ ] **Alerts** — Failure alert fires on intentional FAIL (optional)",
        "- [ ] **Exports** — Failed-sample export / run JSON download works",
        "",
        "## Operational notes",
        "",
        "- Spark migration is **feature complete** (27 expectations). Do not expand allowlist without business approval.",
        "- Kill switch: `DQ_SPARK_EXECUTION_ENABLED=false`",
        "- See `docs/production/` for deployment, monitoring, and rollback guides.",
        "",
    ])
    md_path.write_text("\n".join(lines), encoding="utf-8")
    _write_persistence_benchmark(report, output_dir)
    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Production validation for Spark DQ execution.")
    parser.add_argument("--connection-id", default=CONNECTION_DEFAULT)
    parser.add_argument("--table", default=TABLE_DEFAULT)
    parser.add_argument("--enable-spark", action="store_true", help="Enable Spark routing for validation runs.")
    parser.add_argument(
        "--concurrency",
        default="1,5,10,20",
        help="Comma-separated parallelism levels (default: 1,5,10,20)",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("../docs"))
    parser.add_argument("--skip-concurrency", action="store_true")
    return parser.parse_args()


def main() -> int:
    from datetime import datetime, timezone

    args = parse_args()
    _configure_spark(args.enable_spark)

    report = ValidationReport(
        started_at=datetime.now(timezone.utc).isoformat(),
        connection_id=args.connection_id,
        table_name=args.table,
        spark_enabled=bool(args.enable_spark),
        bulk_persist_enabled=True,
    )

    levels = [int(x.strip()) for x in args.concurrency.split(",") if x.strip()]
    last_exec_id: str | None = None

    if not args.skip_concurrency:
        for level in levels:
            print(f"Running concurrency level {level}...")
            cr = _run_concurrency(
                connection_id=args.connection_id,
                table_name=args.table,
                parallelism=level,
            )
            report.concurrency_results.append(cr)
            for r in cr.runs:
                if r.execution_id:
                    last_exec_id = r.execution_id
            print(
                f"  -> {cr.success_count}/{level} ok, wall={cr.wall_ms}ms, "
                f"sessions {cr.session_count_before}->{cr.session_count_after}"
            )

    report.ui_checks = _ui_api_checks(
        connection_id=args.connection_id,
        table_name=args.table,
        last_execution_id=last_exec_id,
    )
    _write_report(report, args.output_dir)
    print(f"Overall: {report.overall}")
    return 0 if report.overall == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
