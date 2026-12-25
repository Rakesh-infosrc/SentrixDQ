"""Measure API latency for major UX workflows (network + backend; excludes browser render).

Usage (backend running on :8002):
  cd backend && python scripts/benchmark_ux_latency.py
"""

from __future__ import annotations

import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BASE = "http://localhost:8002/api"
CONN = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE = "workspace.synthetic_data.user_session_summary"
OUT_PATH = Path(__file__).resolve().parents[2] / "docs" / "UX_LATENCY_BENCHMARK.json"


@dataclass
class Sample:
    name: str
    method: str
    path: str
    ms: float
    status: int
    ok: bool
    note: str = ""


@dataclass
class WorkflowReport:
    workflow: str
    samples: list[Sample] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        ok_ms = [s.ms for s in self.samples if s.ok]
        return {
            "workflow": self.workflow,
            "calls": len(self.samples),
            "ok": sum(1 for s in self.samples if s.ok),
            "p50_ms": round(statistics.median(ok_ms), 1) if ok_ms else None,
            "p95_ms": round(sorted(ok_ms)[int(len(ok_ms) * 0.95) - 1], 1) if len(ok_ms) >= 2 else (round(ok_ms[0], 1) if ok_ms else None),
            "max_ms": round(max(ok_ms), 1) if ok_ms else None,
            "endpoints": [
                {
                    "name": s.name,
                    "method": s.method,
                    "path": s.path,
                    "ms": round(s.ms, 1),
                    "status": s.status,
                    "ok": s.ok,
                    "note": s.note,
                }
                for s in self.samples
            ],
        }


def _request(method: str, path: str, body: dict | None = None, timeout: float = 120.0) -> tuple[int, float, str]:
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            ms = (time.perf_counter() - started) * 1000
            return resp.status, ms, ""
    except urllib.error.HTTPError as exc:
        ms = (time.perf_counter() - started) * 1000
        return exc.code, ms, exc.read(500).decode(errors="replace")[:200]
    except Exception as exc:
        ms = (time.perf_counter() - started) * 1000
        return 0, ms, str(exc)[:200]


def _bench(name: str, method: str, path: str, *, body: dict | None = None, timeout: float = 120.0) -> Sample:
    status, ms, err = _request(method, path, body, timeout=timeout)
    ok = 200 <= status < 300
    return Sample(name=name, method=method, path=path, ms=ms, status=status, ok=ok, note=err if not ok else "")


def run_benchmarks() -> dict[str, Any]:
    reports: list[WorkflowReport] = []

    # 1. Application startup
    w1 = WorkflowReport("1_application_startup")
    w1.samples.append(_bench("list_connections", "GET", "/integrations/databricks/connections", timeout=30))
    w1.samples.append(_bench("catalog_settings", "GET", "/catalog/settings", timeout=15))
    w1.samples.append(_bench("dashboard_shell", "GET", f"/dashboard/shell?connection_ids={CONN}", timeout=30))
    reports.append(w1)

    # 2. Connection selection / asset load
    w2 = WorkflowReport("2_connection_selection_assets")
    w2.samples.append(_bench("catalog_tables", "GET", f"/catalog/connections/{CONN}/tables?datasource=databricks&include_configured=true", timeout=120))
    reports.append(w2)

    # 3. Table selection (parallel fan-out in UI)
    w3 = WorkflowReport("3_table_selection_fanout")
    enc_table = urllib.parse.quote(TABLE, safe="")
    q = f"connection_id={CONN}"
    w3.samples.append(_bench("list_rules", "GET", f"/tables/databricks/{enc_table}/rules?{q}", timeout=60))
    w3.samples.append(_bench("execution_summary", "GET", f"/tables/databricks/{enc_table}/execution-summary?{q}", timeout=60))
    w3.samples.append(_bench("get_schedule", "GET", f"/tables/databricks/{enc_table}/schedule?{q}", timeout=30))
    w3.samples.append(_bench("columns", "GET", f"/tables/databricks/{enc_table}/columns?{q}", timeout=60))
    w3.samples.append(_bench("table_trend", "GET", f"/tables/databricks/{enc_table}/trend?days=7&{q}", timeout=60))
    w3.samples.append(_bench("upstream_health", "GET", f"/tables/databricks/{enc_table}/upstream-health?{q}", timeout=120))
    reports.append(w3)

    # 4. Rule CRUD (read paths; writes skipped to avoid mutating demo data)
    w4 = WorkflowReport("4_rule_crud_read_paths")
    w4.samples.append(_bench("list_rules_repeat", "GET", f"/tables/databricks/{enc_table}/rules?{q}", timeout=60))
    reports.append(w4)

    # 5. Execution history
    w5 = WorkflowReport("5_execution_history")
    w5.samples.append(_bench("table_history", "GET", f"/history/table/{urllib.parse.quote(TABLE, safe='')}?datasource=databricks&{q}&limit=30", timeout=120))
    reports.append(w5)

    # 6. Dashboard refresh widgets
    w6 = WorkflowReport("6_dashboard_refresh")
    w6.samples.append(_bench("dashboard_kpi", "GET", f"/dashboard/widgets/kpi-context?connection_ids={CONN}", timeout=60))
    w6.samples.append(_bench("dashboard_feed", "GET", f"/dashboard/widgets/feed-failures?connection_ids={CONN}&limit=50", timeout=60))
    w6.samples.append(_bench("governance_data", "GET", f"/dashboard/governance?connection_ids={CONN}&view_mode=monitored&failure_hours=24", timeout=120))
    reports.append(w6)

    # 7. Schedules view
    w7 = WorkflowReport("7_schedules_view")
    w7.samples.append(_bench("scheduler_jobs", "GET", f"/scheduler/jobs?connection_ids={CONN}", timeout=60))
    reports.append(w7)

    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_url": BASE,
        "connection_id": CONN,
        "table": TABLE,
        "workflows": [r.summary() for r in reports],
    }
    return summary


if __name__ == "__main__":
    result = run_benchmarks()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"\nWrote {OUT_PATH}")
