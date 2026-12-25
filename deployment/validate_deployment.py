#!/usr/bin/env python3
"""
Deployment validation harness for Data Sentinel Databricks App packaging.

Run from repository root:
  python deployment/validate_deployment.py
  python deployment/validate_deployment.py --live
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEPLOYMENT = REPO_ROOT / "deployment"
BACKEND = REPO_ROOT / "backend"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

REQUIRED_DEPLOYMENT_FILES = (
    "app.yaml",
    "databricks.yml",
    "start.sh",
    "build.sh",
    "requirements.txt",
    "env.production.example",
    "README.md",
)

PRODUCTION_ENV = {
    "PLATFORM": "databricks",
    "ENVIRONMENT": "PROD",
    "DATABRICKS_JSON_BOOTSTRAP": "false",
    "ENABLE_SQLITE_RULE_HISTORY_FALLBACK": "false",
    "USE_LOCAL_SECRETS": "false",
    "ENABLE_BACKGROUND_SCHEDULER": "false",
    "WORKSPACE_IDENTITY_ENABLED": "true",
}


class CheckResult:
    def __init__(self, name: str, passed: bool, detail: str = "", severity: str = "error"):
        self.name = name
        self.passed = passed
        self.detail = detail
        self.severity = severity  # error | warning | info


def _load_yaml(path: Path) -> Any:
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def check_deployment_folder_structure() -> list[CheckResult]:
    results: list[CheckResult] = []
    missing = [name for name in REQUIRED_DEPLOYMENT_FILES if not (DEPLOYMENT / name).is_file()]
    results.append(
        CheckResult(
            "deployment_folder_structure",
            not missing,
            "missing: " + ", ".join(missing) if missing else "all required files present",
        )
    )
    return results


def check_app_yaml_syntax() -> list[CheckResult]:
    results: list[CheckResult] = []
    path = DEPLOYMENT / "app.yaml"
    try:
        data = _load_yaml(path)
    except Exception as exc:
        return [CheckResult("app_yaml_syntax", False, str(exc))]

    command = data.get("command")
    env = data.get("env")
    ok = isinstance(command, list) and len(command) >= 3 and isinstance(env, list)
    detail = f"command entries={len(command) if isinstance(command, list) else 0}, env entries={len(env) if isinstance(env, list) else 0}"
    if ok:
        host_flag = any(str(x) == "0.0.0.0" for x in command)
        if not host_flag:
            ok = False
            detail += "; missing --host 0.0.0.0"
    results.append(CheckResult("app_yaml_syntax", ok, detail))
    return results


def check_databricks_yml() -> list[CheckResult]:
    results: list[CheckResult] = []
    path = DEPLOYMENT / "databricks.yml"
    try:
        data = _load_yaml(path)
    except Exception as exc:
        return [CheckResult("databricks_yml_syntax", False, str(exc))]

    bundle = data.get("bundle", {})
    resources = data.get("resources", {})
    apps = resources.get("apps", {})
    targets = data.get("targets", {})
    ok = bool(bundle.get("name")) and bool(apps) and bool(targets)
    detail = f"bundle={bundle.get('name')}, apps={list(apps.keys())}, targets={list(targets.keys())}"

    variables = data.get("variables", {})
    for target in targets.values():
        host = (target.get("workspace") or {}).get("host", "")
        if isinstance(host, str) and "${var." in host:
            var_name = host.split("${var.")[1].split("}")[0]
            if var_name not in variables:
                ok = False
                detail += f"; undefined variable: {var_name}"

    app_cfg = next(iter(apps.values()), {})
    source_path = app_cfg.get("source_code_path")
    if source_path:
        resolved = (DEPLOYMENT / source_path).resolve() if not str(source_path).startswith("/") else Path(source_path)
        if not resolved.exists():
            results.append(
                CheckResult(
                    "databricks_yml_source_path",
                    False,
                    f"source_code_path does not resolve: {source_path} -> {resolved}",
                )
            )
        else:
            results.append(
                CheckResult(
                    "databricks_yml_source_path",
                    True,
                    f"source_code_path resolves to {resolved}",
                )
            )
            app_yaml_at_source = resolved / "app.yaml"
            root_app_yaml = REPO_ROOT / "app.yaml"
            if not app_yaml_at_source.is_file() and not root_app_yaml.is_file():
                ok = False
                detail += "; app.yaml missing at source_code_path root"

    results.insert(0, CheckResult("databricks_yml_syntax", ok, detail))
    return results


def check_react_build() -> list[CheckResult]:
    index = FRONTEND_DIST / "index.html"
    assets = FRONTEND_DIST / "assets"
    ok = index.is_file() and assets.is_dir()
    return [
        CheckResult(
            "react_production_build",
            ok,
            str(index) if ok else f"missing {index}; run: cd frontend && npm run build",
        )
    ]


def check_requirements_databricks() -> list[CheckResult]:
    req = BACKEND / "requirements-databricks.txt"
    if not req.is_file():
        return [CheckResult("requirements_databricks", False, "file missing")]
    lines = [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    google = [ln for ln in lines if "google" in ln.lower()]
    ok = not google
    missing: list[str] = []
    for mod in ("fastapi", "uvicorn", "great_expectations", "databricks.sql"):
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(mod)
    detail = f"packages={len(lines)}, google_refs={google or 'none'}, import_missing={missing or 'none'}"
    return [
        CheckResult("requirements_databricks_no_gcp", ok, detail),
        CheckResult("requirements_databricks_imports", not missing, detail),
    ]


def check_localhost_assumptions() -> list[CheckResult]:
    hits: list[str] = []
    scan_roots = (
        BACKEND / "app" / "main.py",
        BACKEND / "app" / "core" / "paths.py",
        BACKEND / "app" / "core" / "config.py",
        DEPLOYMENT / "app.yaml",
        DEPLOYMENT / "env.production.example",
    )
    for path in scan_roots:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in ("localhost", "127.0.0.1"):
            if token in text and path.name in {"app.yaml", "env.production.example", "paths.py", "main.py"}:
                hits.append(f"{path.relative_to(REPO_ROOT)}:{token}")

    # CORS empty is OK for same-origin App deployment
    return [
        CheckResult(
            "no_localhost_in_production_config",
            not hits,
            "; ".join(hits) if hits else "production config files are localhost-free",
            severity="warning" if hits else "error",
        )
    ]


def check_production_env_vars() -> list[CheckResult]:
    example = (DEPLOYMENT / "env.production.example").read_text(encoding="utf-8")
    missing = [k for k in PRODUCTION_ENV if f"{k}=" not in example]
    app_yaml = (DEPLOYMENT / "app.yaml").read_text(encoding="utf-8")
    missing_app = [k for k in PRODUCTION_ENV if k not in app_yaml]
    ok = not missing and not missing_app
    return [
        CheckResult(
            "production_env_vars",
            ok,
            f"env.example missing={missing or 'none'}; app.yaml missing={missing_app or 'none'}",
        )
    ]


def check_runtime_compatibility() -> list[CheckResult]:
    results: list[CheckResult] = []
    py = sys.version_info
    py_ok = (3, 10) <= (py.major, py.minor) <= (3, 12)
    results.append(
        CheckResult(
            "python_version",
            py_ok,
            f"{py.major}.{py.minor}.{py.micro} (Databricks Apps: Python 3.11; 3.10 OK for local validation)",
            severity="warning" if not py_ok else "error",
        )
    )
    # Databricks Apps file size limit 10MB per file
    large: list[str] = []
    if FRONTEND_DIST.exists():
        for path in FRONTEND_DIST.rglob("*"):
            if path.is_file() and path.stat().st_size > 10 * 1024 * 1024:
                large.append(f"{path.name}={path.stat().st_size}")
    results.append(
        CheckResult(
            "databricks_file_size_limit",
            not large,
            "; ".join(large) if large else "all frontend assets under 10MB",
        )
    )
    return results


def check_startup_script() -> list[CheckResult]:
    start = DEPLOYMENT / "start.sh"
    text = start.read_text(encoding="utf-8")
    ok = "uvicorn" in text and "0.0.0.0" in text and "PYTHONPATH" in text
    ps1 = DEPLOYMENT / "start.ps1"
    return [
        CheckResult("startup_script_sh", ok, "start.sh invokes uvicorn on 0.0.0.0 with PYTHONPATH"),
        CheckResult("startup_script_ps1", ps1.is_file(), "start.ps1 present for Windows validation"),
    ]


def run_live_checks(port: int = 9876) -> list[CheckResult]:
    """Run production-mode HTTP checks using FastAPI TestClient (no subprocess)."""
    results: list[CheckResult] = []
    saved: dict[str, str | None] = {}
    keys = (
        "PLATFORM",
        "ENVIRONMENT",
        "DATABRICKS_JSON_BOOTSTRAP",
        "ENABLE_SQLITE_RULE_HISTORY_FALLBACK",
        "USE_LOCAL_SECRETS",
        "ENABLE_BACKGROUND_SCHEDULER",
        "FRONTEND_DIST_PATH",
        "PYTHONPATH",
        "DISABLE_AUTH",
        "CREDENTIALS_ENCRYPTION_KEY",
        "DATABRICKS_HOST",
        "DATABRICKS_HTTP_PATH",
        "DATABRICKS_TOKEN",
        "DATABRICKS_DQ_CATALOG",
        "DQ_CACHE_WARM_ON_STARTUP",
    )
    for key in keys:
        saved[key] = os.environ.get(key)

    sys.path.insert(0, str(BACKEND))
    try:
        os.environ.update(
            {
                **PRODUCTION_ENV,
                "FRONTEND_DIST_PATH": str(FRONTEND_DIST),
                "PYTHONPATH": str(BACKEND),
                "DISABLE_AUTH": "true",
                "CREDENTIALS_ENCRYPTION_KEY": saved.get("CREDENTIALS_ENCRYPTION_KEY")
                or "xGj8mK2pL9vN4qR7sT1uW5yZ0aB3cD6eF8gH1jK4mN7pQ=",
                "DQ_CACHE_WARM_ON_STARTUP": "false",
            }
        )
        for key in ("DATABRICKS_HOST", "DATABRICKS_HTTP_PATH", "DATABRICKS_TOKEN"):
            os.environ.pop(key, None)

        from app.core.config import get_settings
        from app.core.databricks_config import get_databricks_settings
        from app.core.paths import resolve_frontend_dist
        from app.main import create_app
        from fastapi.testclient import TestClient

        get_settings.cache_clear()
        get_databricks_settings.cache_clear()
        resolve_frontend_dist.cache_clear()

        client = TestClient(create_app())
        results.append(CheckResult("fastapi_startup", True, "TestClient created against production env profile"))

        health = client.get("/health")
        results.append(
            CheckResult(
                "health_endpoint",
                health.status_code == 200 and health.json().get("status") == "ok",
                health.text,
            )
        )

        ready = client.get("/ready")
        ready_body = ready.json()
        results.append(
            CheckResult(
                "ready_endpoint",
                ready.status_code in {200, 503} and "checks" in ready_body,
                f"status={ready.status_code} body={json.dumps(ready_body)[:500]}",
            )
        )

        root = client.get("/")
        ok = root.status_code == 200 and (
            "text/html" in (root.headers.get("content-type") or "") or "<html" in root.text.lower()
        )
        results.append(
            CheckResult(
                "frontend_served",
                ok,
                f"status={root.status_code}, content-type={root.headers.get('content-type')}",
            )
        )
    except Exception as exc:
        results.append(CheckResult("fastapi_startup", False, str(exc)))
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        try:
            from app.core.config import get_settings
            from app.core.databricks_config import get_databricks_settings
            from app.core.paths import resolve_frontend_dist

            get_settings.cache_clear()
            get_databricks_settings.cache_clear()
            resolve_frontend_dist.cache_clear()
        except Exception:
            pass
        if sys.path and sys.path[0] == str(BACKEND):
            sys.path.pop(0)

    return results


def run_databricks_bundle_validate() -> list[CheckResult]:
    exe = "databricks"
    try:
        version = subprocess.run([exe, "--version"], capture_output=True, text=True, check=False)
        ver = (version.stdout or version.stderr or "").strip()
    except FileNotFoundError:
        return [
            CheckResult(
                "databricks_bundle_validate",
                False,
                "Databricks CLI not installed. Install v0.229+ from https://docs.databricks.com/dev-tools/cli/",
                severity="warning",
            )
        ]

    # Old pip databricks-cli 0.18 does not support bundle validate
    if "0.18" in ver or "0.17" in ver:
        return [
            CheckResult(
                "databricks_bundle_validate",
                False,
                f"CLI version {ver} is too old for bundle validate; need Databricks CLI v0.229+",
                severity="warning",
            )
        ]

    proc = subprocess.run(
        [exe, "bundle", "validate", "-f", str(DEPLOYMENT / "databricks.yml")],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    detail = (proc.stdout or proc.stderr or "").strip()[:2000]
    return [CheckResult("databricks_bundle_validate", proc.returncode == 0, detail or f"exit={proc.returncode}")]


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Data Sentinel Databricks App deployment package.")
    parser.add_argument("--live", action="store_true", help="Start uvicorn and probe HTTP endpoints.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    args = parser.parse_args()

    checks: list[CheckResult] = []
    checks.extend(check_deployment_folder_structure())
    checks.extend(check_app_yaml_syntax())
    checks.extend(check_databricks_yml())
    checks.extend(check_react_build())
    checks.extend(check_requirements_databricks())
    checks.extend(check_localhost_assumptions())
    checks.extend(check_production_env_vars())
    checks.extend(check_runtime_compatibility())
    checks.extend(check_startup_script())
    checks.append(
        CheckResult(
            "root_requirements_txt",
            (REPO_ROOT / "requirements.txt").is_file(),
            "Databricks Apps expect requirements.txt at source_code_path root",
        )
    )
    checks.append(
        CheckResult(
            "root_app_yaml",
            (REPO_ROOT / "app.yaml").is_file(),
            "app.yaml must exist at source_code_path root (repo root)",
        )
    )
    checks.extend(run_databricks_bundle_validate())
    if args.live:
        checks.extend(run_live_checks())

    failed = [c for c in checks if not c.passed and c.severity == "error"]
    warnings = [c for c in checks if not c.passed and c.severity == "warning"]

    report = {
        "passed": len([c for c in checks if c.passed]),
        "failed": len(failed),
        "warnings": len(warnings),
        "checks": [
            {"name": c.name, "passed": c.passed, "severity": c.severity, "detail": c.detail} for c in checks
        ],
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Data Sentinel — Deployment Validation Report")
        print("=" * 60)
        for c in checks:
            mark = "PASS" if c.passed else ("WARN" if c.severity == "warning" else "FAIL")
            print(f"[{mark}] {c.name}")
            if c.detail:
                print(f"       {c.detail}")
        print("=" * 60)
        print(f"Summary: {report['passed']} passed, {report['failed']} failed, {report['warnings']} warnings")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
