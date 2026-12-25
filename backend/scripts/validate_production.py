#!/usr/bin/env python3
"""
Phase 4 — Production validation harness for Data Sentinel Databricks Apps.

Run from repository root:
  python backend/scripts/validate_production.py
  python backend/scripts/validate_production.py --live --base-url http://127.0.0.1:8000
  python backend/scripts/validate_production.py --json --benchmark

Exit code 1 when any P0 check fails.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
DOCS = REPO_ROOT / "docs" / "migration"

PRODUCTION_ENV = {
    "PLATFORM": "databricks",
    "ENVIRONMENT": "PROD",
    "DATABRICKS_JSON_BOOTSTRAP": "false",
    "ENABLE_SQLITE_RULE_HISTORY_FALLBACK": "false",
    "USE_LOCAL_SECRETS": "false",
    "ENABLE_BACKGROUND_SCHEDULER": "false",
    "WORKSPACE_IDENTITY_ENABLED": "true",
    "WORKSPACE_IDENTITY_DEV_SIMULATE": "true",
    "DATABRICKS_HOST": os.getenv("DATABRICKS_HOST", "adb-test.azuredatabricks.net"),
    "DATABRICKS_HTTP_PATH": os.getenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/validation"),
    "DATABRICKS_DQ_CATALOG": "dq_bootstrap",
    "WORKSPACE_DEV_USERNAME": "prod.validator@workspace.local",
    "WORKSPACE_DEV_EMAIL": "prod.validator@workspace.local",
    "DISABLE_AUTH": "false",
    "FRONTEND_DIST_PATH": str(REPO_ROOT / "frontend" / "dist"),
    "PYTHONPATH": str(BACKEND),
    "DQ_CACHE_WARM_ON_STARTUP": "false",
}


def _apply_env() -> None:
    for key, value in PRODUCTION_ENV.items():
        os.environ[key] = str(value)
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings
    from app.core.paths import resolve_frontend_dist

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    resolve_frontend_dist.cache_clear()


def _build_test_client():
    from fastapi.testclient import TestClient
    from app.main import create_app

    return TestClient(create_app())


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 4 production validation")
    parser.add_argument("--live", action="store_true", help="Probe live base URL")
    parser.add_argument("--base-url", default=os.getenv("PRODUCTION_VALIDATE_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--json", action="store_true", help="JSON output only")
    parser.add_argument("--benchmark", action="store_true", help="Include performance benchmarks")
    parser.add_argument("--write-reports", action="store_true", help="Write JSON artifacts to docs/migration/")
    args = parser.parse_args()

    sys.path.insert(0, str(BACKEND))
    _apply_env()

    from app.services.platform.production_validation import (
        run_benchmarks,
        run_live_validation,
        run_local_validation,
    )

    client = None if args.live else _build_test_client()

    if args.live:
        report = run_live_validation(args.base_url)
        bench = {"note": "live mode — run --benchmark without --live for local samples"}
    else:
        report = run_local_validation(client=client)
        bench = run_benchmarks(client=client) if args.benchmark else {}

    payload = {
        "validation": report.to_dict(),
        "benchmark": bench,
        "p0_blockers": [
            {"id": c.id, "name": c.name, "detail": c.detail}
            for c in report.p0_open
        ],
    }

    if args.write_reports:
        DOCS.mkdir(parents=True, exist_ok=True)
        (DOCS / "PHASE4_VALIDATION_RESULTS.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        if bench:
            (DOCS / "PHASE4_BENCHMARK_RESULTS.json").write_text(json.dumps(bench, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print("Data Sentinel — Phase 4 Production Validation")
        print("=" * 60)
        for c in report.checks:
            mark = "PASS" if c.passed else "FAIL"
            print(f"[{mark}] ({c.severity}) {c.category}/{c.id}: {c.name}")
            if c.detail:
                print(f"       {c.detail}")
        print("=" * 60)
        print(f"Summary: {report.passed}/{len(report.checks)} passed, P0 failures={report.failed}")
        if report.p0_open:
            print("P0 blockers:")
            for c in report.p0_open:
                print(f"  - {c.id}: {c.detail}")
        if bench.get("summary"):
            print("\nBenchmarks (avg ms):")
            for path, stats in bench["summary"].items():
                print(f"  {path}: {stats['avg_ms']}ms")

    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
