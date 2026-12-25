"""Benchmark Metadata Serving Layer — before/after, cold/warm latency.

Usage (backend running on :8002):
  cd backend && python scripts/benchmark_metadata_cache.py --phase after --warm 3 --iterations 10
  cd backend && python scripts/benchmark_metadata_cache.py --phase before
"""

from __future__ import annotations

import argparse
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
OUT_JSON = Path(__file__).resolve().parents[2] / "docs" / "METADATA_CACHE_BENCHMARK.json"
OUT_MD = Path(__file__).resolve().parents[2] / "docs" / "METADATA_CACHE_BENCHMARK.md"


@dataclass
class Sample:
    name: str
    path: str
    ms: float
    status: int
    ok: bool


@dataclass
class Workflow:
    name: str
    samples: list[Sample] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        ok_ms = [s.ms for s in self.samples if s.ok]
        return {
            "workflow": self.name,
            "calls": len(self.samples),
            "ok": sum(1 for s in self.samples if s.ok),
            "p50_ms": round(statistics.median(ok_ms), 1) if ok_ms else None,
            "p95_ms": round(sorted(ok_ms)[int(len(ok_ms) * 0.95) - 1], 1) if len(ok_ms) >= 2 else (round(ok_ms[0], 1) if ok_ms else None),
            "avg_ms": round(statistics.mean(ok_ms), 1) if ok_ms else None,
            "max_ms": round(max(ok_ms), 1) if ok_ms else None,
        }


def _request(path: str, timeout: float = 120.0) -> tuple[int, float]:
    url = f"{BASE}{path}"
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            resp.read()
            return resp.status, (time.perf_counter() - started) * 1000
    except urllib.error.HTTPError as exc:
        return exc.code, (time.perf_counter() - started) * 1000


def _bench(name: str, path: str, *, timeout: float = 120.0) -> Sample:
    status, ms = _request(path, timeout=timeout)
    return Sample(name=name, path=path, ms=ms, status=status, ok=200 <= status < 300)


def _clear_cache_via_diagnostics() -> None:
    """Best-effort: no public clear endpoint; cold runs rely on process restart or --cold note."""
    pass


def run_benchmark(*, iterations: int, warm: int, phase: str, cold: bool) -> dict[str, Any]:
    enc_table = urllib.parse.quote(TABLE, safe="")
    q = f"connection_id={CONN}"

    endpoints = [
        ("connections", f"/integrations/databricks/connections"),
        ("catalog_tables", f"/catalog/connections/{CONN}/tables?datasource=databricks&include_configured=true"),
        ("rules", f"/tables/databricks/{enc_table}/rules?{q}"),
        ("schedule", f"/tables/databricks/{enc_table}/schedule?{q}"),
        ("execution_summary", f"/tables/databricks/{enc_table}/execution-summary?{q}"),
        ("dashboard_shell", f"/dashboard/shell?connection_ids={CONN}"),
        ("execution_history", f"/history/table/{urllib.parse.quote(TABLE, safe='')}?datasource=databricks&{q}&limit=30"),
    ]

    if warm > 0 and phase == "after":
        for _ in range(warm):
            for _, path in endpoints:
                _request(path, timeout=60)

    workflows: list[Workflow] = []
    for name, path in endpoints:
        wf = Workflow(name)
        for _ in range(iterations):
            if cold:
                _clear_cache_via_diagnostics()
            wf.samples.append(_bench(name, path))
        workflows.append(wf)

    cache_stats: dict[str, Any] = {}
    try:
        with urllib.request.urlopen(f"{BASE}/admin/diagnostics", timeout=15) as resp:
            data = json.loads(resp.read().decode())
            cache_stats = data.get("metadata_cache") or {}
    except Exception as exc:
        cache_stats = {"error": str(exc)}

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": phase,
        "iterations": iterations,
        "warm_passes": warm,
        "cold_between_iterations": cold,
        "base_url": BASE,
        "workflows": [w.summary() for w in workflows],
        "metadata_cache": cache_stats,
    }


def _write_markdown(report: dict[str, Any]) -> None:
    lines = [
        "# Metadata Cache Benchmark",
        "",
        f"Generated: {report.get('generated_at')}",
        f"Phase: **{report.get('phase')}**",
        "",
        "| Workflow | p50 (ms) | p95 (ms) | avg (ms) |",
        "|----------|----------|----------|----------|",
    ]
    for w in report.get("workflows") or []:
        lines.append(
            f"| {w.get('workflow')} | {w.get('p50_ms')} | {w.get('p95_ms')} | {w.get('avg_ms')} |"
        )
    mc = report.get("metadata_cache") or {}
    if mc:
        lines.extend(
            [
                "",
                "## Cache statistics",
                "",
                f"- Hit ratio: {mc.get('hit_ratio')}",
                f"- Hits: {mc.get('hits')} / Misses: {mc.get('misses')}",
                f"- Stale served: {mc.get('stale_served')}",
                f"- Warehouse queries avoided: {mc.get('warehouse_queries_avoided')}",
                f"- Entries: {mc.get('entries')}",
            ]
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark metadata serving layer")
    parser.add_argument("--phase", choices=("before", "after"), default="after")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--warm", type=int, default=3, help="Warm-up passes before measured iterations")
    parser.add_argument("--cold", action="store_true", help="Attempt cold read each iteration (restart server for true cold)")
    args = parser.parse_args()

    report = run_benchmark(
        iterations=max(1, args.iterations),
        warm=max(0, args.warm),
        phase=args.phase,
        cold=args.cold,
    )
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _write_markdown(report)
    print(json.dumps(report, indent=2))
    print(f"\nWrote {OUT_JSON} and {OUT_MD}")


if __name__ == "__main__":
    main()
