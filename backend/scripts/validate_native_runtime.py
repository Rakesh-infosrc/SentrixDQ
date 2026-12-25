"""
Native runtime validation for Databricks Apps (Phase 3).

Run from repository root:
  python backend/scripts/validate_native_runtime.py
  python backend/scripts/validate_native_runtime.py --live
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"

PRODUCTION_ENV = {
    "PLATFORM": "databricks",
    "ENVIRONMENT": "PROD",
    "DATABRICKS_JSON_BOOTSTRAP": "false",
    "ENABLE_SQLITE_RULE_HISTORY_FALLBACK": "false",
    "USE_LOCAL_SECRETS": "false",
    "ENABLE_BACKGROUND_SCHEDULER": "false",
    "WORKSPACE_IDENTITY_ENABLED": "true",
}


def _apply_env(overrides: dict[str, str]) -> None:
    for key, value in overrides.items():
        os.environ[key] = value
    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()


def check_native_flags() -> list[dict[str, Any]]:
    from app.services.platform.native_mode import (
        delta_only_mode,
        is_native_production,
        local_secrets_allowed,
        use_apscheduler,
        use_workflow_scheduler,
    )

    return [
        {"check": "delta_only_mode", "ok": delta_only_mode()},
        {"check": "local_secrets_allowed", "ok": not local_secrets_allowed()},
        {"check": "use_apscheduler", "ok": not use_apscheduler()},
        {"check": "use_workflow_scheduler", "ok": use_workflow_scheduler()},
        {"check": "is_native_production", "ok": is_native_production()},
    ]


def check_workspace_identity() -> dict[str, Any]:
    from app.services.databricks.workspace_identity import (
        is_workspace_identity_active,
        warehouse_http_path,
        workspace_host,
    )

    host = workspace_host()
    http_path = warehouse_http_path()
    return {
        "check": "workspace_identity",
        "active": is_workspace_identity_active(),
        "host_set": bool(host),
        "http_path_set": bool(http_path),
        "ok": is_workspace_identity_active() and bool(host) and bool(http_path),
        "host": host,
        "http_path": http_path,
    }


def check_live_endpoints(base_url: str) -> list[dict[str, Any]]:
    import urllib.request

    results: list[dict[str, Any]] = []
    for path in ("/health", "/ready", "/api/workspace/config"):
        url = f"{base_url.rstrip('/')}{path}"
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                payload = json.loads(body) if body else {}
                results.append({"path": path, "status": resp.status, "ok": resp.status < 300, "body": payload})
        except Exception as exc:
            results.append({"path": path, "ok": False, "error": str(exc)})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Databricks native runtime configuration.")
    parser.add_argument("--live", action="store_true", help="Probe live App HTTP endpoints")
    parser.add_argument("--base-url", default=os.getenv("NATIVE_VALIDATE_BASE_URL", "http://127.0.0.1:8000"))
    args = parser.parse_args()

    sys.path.insert(0, str(BACKEND))
    _apply_env(PRODUCTION_ENV)

    report: dict[str, Any] = {
        "production_env": PRODUCTION_ENV,
        "native_flags": check_native_flags(),
        "workspace_identity": check_workspace_identity(),
    }
    if args.live:
        report["live_endpoints"] = check_live_endpoints(args.base_url)

    all_ok = all(item.get("ok") for item in report["native_flags"])
    wi = report["workspace_identity"]
    if wi.get("active") and not (wi.get("host_set") and wi.get("http_path_set")):
        all_ok = False

    print(json.dumps(report, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
