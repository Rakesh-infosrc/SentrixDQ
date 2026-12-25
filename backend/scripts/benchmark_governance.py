"""Benchmark GET /dashboard/governance — query count and latency."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND / ".env")

DEFAULT_CID = "5402b4d3-7e6e-48fc-8138-eaad53fcec90"
DEFAULT_API = "http://127.0.0.1:8002"


def _fetch(url: str, timeout: float) -> tuple[float, dict]:
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return elapsed_ms, body


def _classify(ms: float) -> str:
    if ms < 2000:
        return "GREEN"
    if ms <= 10000:
        return "YELLOW"
    return "RED"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=DEFAULT_API)
    parser.add_argument("--connection-id", default=DEFAULT_CID)
    parser.add_argument("--mode", default="monitored")
    parser.add_argument("--failure-hours", type=int, default=24)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--bypass-snapshot", action="store_true")
    args = parser.parse_args()

    q = urllib.parse.urlencode(
        {
            "connection_ids": args.connection_id,
            "mode": args.mode,
            "failure_hours": str(args.failure_hours),
            "bypass_snapshot": "true" if args.bypass_snapshot else "false",
        }
    )
    url = f"{args.api.rstrip('/')}/dashboard/governance?{q}"

    results: list[dict] = []
    for i in range(max(1, args.runs)):
        try:
            elapsed_ms, body = _fetch(url, args.timeout)
            meta = body.get("_meta") or {}
            results.append(
                {
                    "run": i + 1,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "classification": _classify(elapsed_ms),
                    "read_mode": meta.get("read_mode"),
                    "delta_queries": meta.get("delta_queries"),
                    "asset_count": len(body.get("assets") or []),
                }
            )
        except Exception as exc:
            results.append({"run": i + 1, "error": str(exc)[:300]})

    ok = [r["elapsed_ms"] for r in results if "elapsed_ms" in r]
    report = {
        "endpoint": "/dashboard/governance",
        "url": url,
        "runs": results,
        "summary": {
            "min_ms": min(ok) if ok else None,
            "max_ms": max(ok) if ok else None,
            "avg_ms": round(statistics.mean(ok), 1) if ok else None,
            "p50_ms": round(statistics.median(ok), 1) if ok else None,
        },
        "notes": {
            "before_optimization": "~90000ms timeout, ~6-9 Delta queries (table_runs + rule_results joins)",
            "after_optimization": "table_summaries only; snapshot TTL 60s; target <2000ms",
        },
    }
    print(json.dumps(report, indent=2))
    out = BACKEND.parent / "docs" / "governance_benchmark_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nWrote {out}", file=sys.stderr)
    return 0 if ok and max(ok) < 2000 else (1 if ok else 2)


if __name__ == "__main__":
    raise SystemExit(main())
