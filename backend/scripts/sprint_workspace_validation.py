#!/usr/bin/env python3
"""
Production Validation Sprint — validate Data Sentinel in a real Databricks workspace.

No feature changes. Deploy and validate only.

Usage:
  # Local production-profile sprint (automated)
  python backend/scripts/sprint_workspace_validation.py --write-reports

  # Live deployed App
  python backend/scripts/sprint_workspace_validation.py --live --base-url https://<app-url> \\
    --obo-token "$TOKEN" --scheduler-token "$SCHEDULER_SECRET"

  # Workspace SQL/UC/secret checks (operator supplies credentials file, never commit)
  python backend/scripts/sprint_workspace_validation.py --credentials-file /path/creds.json --write-reports

Exit 1 when any P0 check fails. Exit 2 when P0 checks are blocked (live workspace required).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
SPRINT_DOCS = REPO_ROOT / "docs" / "validation-sprint"
EVIDENCE = SPRINT_DOCS / "evidence"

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
    "WORKSPACE_DEV_USERNAME": "sprint.validator@workspace.local",
    "WORKSPACE_DEV_EMAIL": "sprint.validator@workspace.local",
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


def _build_client():
    from fastapi.testclient import TestClient
    from app.main import create_app

    return TestClient(create_app())


def _write_reports(report: dict, bench: dict | None = None) -> None:
    SPRINT_DOCS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "logs").mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "screenshots").mkdir(parents=True, exist_ok=True)
    (SPRINT_DOCS / "SPRINT_VALIDATION_RESULTS.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    if bench:
        (SPRINT_DOCS / "SPRINT_BENCHMARK_RESULTS.json").write_text(
            json.dumps(bench, indent=2), encoding="utf-8"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Production Validation Sprint")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--base-url", default=os.getenv("SPRINT_VALIDATE_BASE_URL", ""))
    parser.add_argument("--obo-token", default=os.getenv("SPRINT_OBO_TOKEN", ""))
    parser.add_argument("--scheduler-token", default=os.getenv("SCHEDULER_SECRET_TOKEN", ""))
    parser.add_argument("--credentials-file", type=Path, default=None)
    parser.add_argument("--write-reports", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(BACKEND))
    _apply_env()

    from app.services.platform.production_validation import run_benchmarks
    from app.services.platform.sprint_validation import (
        run_sprint_live,
        run_sprint_local,
        run_workspace_provider_checks,
    )

    if args.live:
        if not args.base_url:
            print("ERROR: --live requires --base-url", file=sys.stderr)
            return 2
        sprint = run_sprint_live(
            args.base_url,
            obo_token=args.obo_token or None,
            scheduler_token=args.scheduler_token or None,
        )
        bench = None
    else:
        client = _build_client()
        sprint = run_sprint_local(client=client)
        bench = run_benchmarks(client=client)

    if args.credentials_file:
        provider_checks = run_workspace_provider_checks(args.credentials_file)
        for pc in provider_checks:
            existing = next((c for c in sprint.checks if c.id == pc.id), None)
            if existing:
                existing.status = pc.status
                existing.detail = pc.detail
            else:
                sprint.checks.append(pc)

    payload = {"sprint": sprint.to_dict(), "benchmark": bench}
    if args.write_reports:
        _write_reports(payload, bench)

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print("Data Sentinel — Production Validation Sprint")
        print("=" * 60)
        print(f"Mode: {sprint.mode}  Base: {sprint.base_url or 'local'}")
        for c in sprint.checks:
            print(f"[{c.status.upper():7}] ({c.priority}) #{c.area:02d} {c.name}")
            if c.detail:
                print(f"          {c.detail}")
            if c.duration_ms is not None:
                print(f"          duration_ms={c.duration_ms}")
        print("=" * 60)
        s = sprint.to_dict()["summary"]
        print(
            f"Summary: {s['passed']}/{s['total']} passed, "
            f"failed={s['failed']}, blocked={s['blocked']}, P0 failed={s['p0_failed']}, P0 blocked={s['p0_blocked']}"
        )
        if bench and bench.get("summary"):
            print("\nTimings (avg ms):")
            for path, stats in bench["summary"].items():
                print(f"  {path}: {stats['avg_ms']}")

    if sprint.p0_failed:
        return 1
    if sprint.p0_blocked:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
