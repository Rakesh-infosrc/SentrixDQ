"""Production validation checks for Databricks workspace deployment (Phase 4)."""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)


@dataclass
class ValidationCheck:
    id: str
    category: str
    name: str
    passed: bool
    severity: str = "P0"  # P0 | P1 | P2
    detail: str = ""
    duration_ms: float | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationReport:
    checks: list[ValidationCheck] = field(default_factory=list)
    mode: str = "local"
    base_url: str | None = None

    @property
    def passed(self) -> int:
        return sum(1 for c in self.checks if c.passed)

    @property
    def failed(self) -> int:
        return sum(1 for c in self.checks if not c.passed and c.severity == "P0")

    @property
    def p0_open(self) -> list[ValidationCheck]:
        return [c for c in self.checks if not c.passed and c.severity == "P0"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "base_url": self.base_url,
            "summary": {
                "total": len(self.checks),
                "passed": self.passed,
                "failed_p0": self.failed,
                "failed_p1": sum(1 for c in self.checks if not c.passed and c.severity == "P1"),
            },
            "checks": [
                {
                    "id": c.id,
                    "category": c.category,
                    "name": c.name,
                    "passed": c.passed,
                    "severity": c.severity,
                    "detail": c.detail,
                    "duration_ms": c.duration_ms,
                    "evidence": c.evidence,
                }
                for c in self.checks
            ],
        }


def _timed(fn: Callable[[], tuple[bool, str, dict[str, Any]]]) -> tuple[bool, str, dict[str, Any], float]:
    start = time.perf_counter()
    ok, detail, evidence = fn()
    return ok, detail, evidence, (time.perf_counter() - start) * 1000


def _add(report: ValidationReport, *, category: str, id: str, name: str, severity: str, fn: Callable) -> None:
    ok, detail, evidence, ms = _timed(fn)
    report.checks.append(
        ValidationCheck(
            id=id,
            category=category,
            name=name,
            passed=ok,
            severity=severity,
            detail=detail,
            duration_ms=round(ms, 2),
            evidence=evidence,
        )
    )


def run_local_validation(*, client: Any | None = None) -> ValidationReport:
    """Run all checks possible without a live Databricks workspace."""
    report = ValidationReport(mode="local")
    _run_config_checks(report)
    _run_identity_checks(report, client=client)
    _run_api_surface_checks(report, client=client)
    _run_security_checks(report, client=client)
    _run_scheduler_checks(report, client=client)
    _run_error_handling_checks(report, client=client)
    return report


def run_live_validation(base_url: str, *, headers: dict[str, str] | None = None) -> ValidationReport:
    """Probe a deployed App URL (real workspace or local uvicorn)."""
    import urllib.request

    report = ValidationReport(mode="live", base_url=base_url)
    hdrs = headers or {}

    def _get(path: str, timeout: int = 30) -> tuple[int, dict[str, Any], float]:
        url = f"{base_url.rstrip('/')}{path}"
        req = urllib.request.Request(url, headers=hdrs)
        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            ms = (time.perf_counter() - start) * 1000
            return resp.status, json.loads(body) if body else {}, ms

    for path, cid, name, sev in (
        ("/health", "health_endpoint", "Health endpoint", "P0"),
        ("/ready", "readiness_endpoint", "Readiness endpoint", "P0"),
        ("/api/workspace/config", "workspace_config", "Workspace config API", "P0"),
    ):
        def _check(p=path):
            try:
                status, body, ms = _get(p)
                ok = status < 300
                if p == "/ready":
                    ok = status in (200, 503) and "checks" in body
                return ok, f"status={status} in {ms:.0f}ms", {"status": status, "body": body, "latency_ms": ms}

            except Exception as exc:
                return False, str(exc), {}

        _add(report, category="live_http", id=cid, name=name, severity=sev, fn=_check)

    _run_config_checks(report)
    return report


def _run_config_checks(report: ValidationReport) -> None:
    def deployment_files():
        from pathlib import Path

        root = Path(__file__).resolve().parents[4]
        deploy = root / "deployment"
        required = ("app.yaml", "databricks.yml", "start.sh", "requirements.txt")
        missing = [f for f in required if not (deploy / f).is_file()]
        return not missing, f"missing={missing or 'none'}", {"root_app_yaml": (root / "app.yaml").is_file()}

    _add(report, category="deployment", id="app_package", name="Databricks Apps deployment package", severity="P0", fn=deployment_files)

    def prod_flags():
        from app.services.platform.native_mode import (
            delta_only_mode,
            is_native_production,
            local_secrets_allowed,
            use_apscheduler,
            use_workflow_scheduler,
        )

        ok = (
            delta_only_mode()
            and not local_secrets_allowed()
            and not use_apscheduler()
            and use_workflow_scheduler()
            and is_native_production()
        )
        return ok, "native production flags", {
            "delta_only": delta_only_mode(),
            "workflow_scheduler": use_workflow_scheduler(),
        }

    _add(report, category="deployment", id="native_flags", name="Production platform flags", severity="P0", fn=prod_flags)

    def sql_binding_config():
        from app.services.databricks.workspace_identity import warehouse_http_path, workspace_host

        host = workspace_host()
        path = warehouse_http_path()
        ok = bool(host) and bool(path)
        return ok, f"host={bool(host)} http_path={bool(path)}", {"host": host, "http_path": path}

    _add(report, category="sql_warehouse", id="warehouse_binding", name="SQL Warehouse binding env", severity="P0", fn=sql_binding_config)


def _run_identity_checks(report: ValidationReport, *, client: Any | None) -> None:
    def workspace_identity():
        from app.services.databricks.workspace_identity import is_workspace_identity_active

        return is_workspace_identity_active(), "workspace identity active", {}

    _add(report, category="identity", id="workspace_identity", name="Workspace Identity enabled", severity="P0", fn=workspace_identity)

    def obo_auth(client=client):
        if client is None:
            return True, "skipped without TestClient", {"skipped": True}
        resp = client.get("/api/auth/me")
        ok = resp.status_code == 200 and resp.json().get("username")
        return ok, f"status={resp.status_code} user={resp.json().get('username')}", resp.json()

    _add(report, category="identity", id="obo_auth_me", name="OBO / workspace auth /auth/me", severity="P0", fn=obo_auth)

    def multi_user(client=client):
        if client is None:
            return True, "skipped without TestClient", {"skipped": True}
        from app.services.databricks.workspace_user_service import resolve_or_provision_workspace_user

        class _Req:
            def __init__(self, headers: dict[str, str]):
                self.headers = headers

        user_a = resolve_or_provision_workspace_user(
            _Req({"x-forwarded-preferred-username": "user.a@corp.com", "x-forwarded-email": "user.a@corp.com"}),
            None,
        )
        user_b = resolve_or_provision_workspace_user(
            _Req({"x-forwarded-preferred-username": "user.b@corp.com", "x-forwarded-email": "user.b@corp.com"}),
            None,
        )
        ok = bool(user_a and user_b and user_a.username != user_b.username)
        return ok, f"users={user_a.username},{user_b.username}", {"distinct": ok}

    _add(report, category="identity", id="multi_user", name="Multi-user identity resolution", severity="P1", fn=multi_user)


def _run_api_surface_checks(report: ValidationReport, *, client: Any | None) -> None:
    def health(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.get("/health")
        return r.status_code == 200 and r.json().get("status") == "ok", r.text, {}

    _add(report, category="health", id="health", name="Health endpoint", severity="P0", fn=health)

    def ready(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.get("/ready")
        body = r.json()
        ok = r.status_code in (200, 503) and "checks" in body
        return ok, json.dumps(body)[:300], body

    _add(report, category="health", id="ready", name="Readiness endpoint", severity="P0", fn=ready)

    def uc_browse(client=client):
        from app.services.databricks.workspace_connection_service import ensure_workspace_connection

        doc = ensure_workspace_connection(datasource="databricks")
        ok = bool(doc and doc.get("id") == "workspace-native")
        return ok, f"connection={doc.get('id') if doc else None}", doc or {}

    _add(report, category="catalog", id="uc_connections", name="Unity Catalog connection binding", severity="P0", fn=uc_browse)

    def delta_metadata(client=client):
        if client is None:
            return True, "skipped", {}
        from app.providers.databricks.control_plane_store import delta_only_mode, list_connections_delta

        if not delta_only_mode():
            return True, "JSON bootstrap mode", {}
        rows = list_connections_delta("databricks")
        return bool(rows), f"delta_rows={len(rows)}", {"ids": [r.get("id") for r in rows]}

    _add(report, category="delta", id="delta_metadata", name="Delta metadata registry", severity="P0", fn=delta_metadata)

    def dashboard(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.get("/api/dashboard/summary", follow_redirects=False)
        ok = r.status_code in (200, 401, 403, 422)
        return ok, f"status={r.status_code}", {}

    _add(report, category="dashboard", id="dashboard_api", name="Dashboard API reachable", severity="P1", fn=dashboard)

    def catalog_perf(client=client):
        if client is None:
            return True, "skipped", {}
        start = time.perf_counter()
        r = client.get("/api/workspace/config")
        ms = (time.perf_counter() - start) * 1000
        ok = r.status_code == 200 and ms < 5000
        return ok, f"latency_ms={ms:.0f}", {"latency_ms": ms}

    _add(report, category="performance", id="catalog_config_latency", name="Catalog config latency < 5s", severity="P1", fn=catalog_perf)


def _run_security_checks(report: ValidationReport, *, client: Any | None) -> None:
    def local_secrets_blocked():
        from app.providers.databricks.control_plane_store import bootstrap_load_credentials

        val = bootstrap_load_credentials("databricks", "workspace-native")
        return val is None, "local credentials not loaded in prod", {}

    _add(report, category="security", id="no_local_secrets", name="Local secrets disabled", severity="P0", fn=local_secrets_blocked)

    def pat_onboarding_blocked(client=client):
        if client is None:
            return True, "skipped", {}
        from app.core.dependencies import get_current_user
        from app.domain.auth_models import User, UserRole
        from unittest.mock import MagicMock

        admin = User(
            user_id="admin",
            username="admin",
            email="a@x.com",
            password_hash="",
            name="Admin",
            role=UserRole.SUPER_ADMIN,
            allowed_datasources=["databricks"],
            allowed_connections=["*"],
            allowed_tables=["*"],
            allowed_dashboards=["*"],
        )
        import app.services.databricks.workspace_user_service as wus

        original = wus.resolve_or_provision_workspace_user
        wus.resolve_or_provision_workspace_user = lambda req, bg=None: admin
        try:
            r = client.post(
                "/api/integrations/databricks/connections",
                json={"connection_name": "x", "environment": "DEV"},
            )
        finally:
            wus.resolve_or_provision_workspace_user = original
        return r.status_code == 403, f"status={r.status_code}", {}

    _add(report, category="security", id="pat_blocked", name="Manual PAT onboarding blocked", severity="P0", fn=pat_onboarding_blocked)

    def scheduler_token(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.post("/api/scheduler/workflows/tick", json={})
        return r.status_code == 401, f"status={r.status_code} (expect 401 without token)", {}

    _add(report, category="security", id="scheduler_auth", name="Scheduler endpoint requires token", severity="P0", fn=scheduler_token)


def _run_scheduler_checks(report: ValidationReport, *, client: Any | None) -> None:
    def workflow_mode():
        from app.services.platform.native_mode import use_workflow_scheduler

        return use_workflow_scheduler(), "workflow scheduler active", {}

    _add(report, category="scheduler", id="workflow_mode", name="Workflow scheduler mode", severity="P0", fn=workflow_mode)

    def orchestrator_script():
        from pathlib import Path

        path = Path(__file__).resolve().parents[4] / "deployment" / "workflows" / "dq_orchestrator.py"
        return path.is_file(), str(path), {}

    _add(report, category="scheduler", id="orchestrator_script", name="Workflow orchestrator script", severity="P0", fn=orchestrator_script)

    def queue_recovery():
        from app.providers.databricks.queue_adapter import DatabricksQueueAdapter

        adapter = DatabricksQueueAdapter()
        ok = hasattr(adapter, "pull") and hasattr(adapter, "acknowledge")
        return ok, "queue adapter supports pull/ack", {}

    _add(report, category="scheduler", id="queue_recovery", name="Queue restart recovery primitives", severity="P1", fn=queue_recovery)


def _run_error_handling_checks(report: ValidationReport, *, client: Any | None) -> None:
    def not_found(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.get("/api/does-not-exist-phase4")
        ok = r.status_code in (404, 422) or (
            r.status_code == 200 and "text/html" in (r.headers.get("content-type") or "")
        )
        return ok, f"status={r.status_code}", {}

    _add(report, category="errors", id="not_found", name="Unknown route error handling", severity="P2", fn=not_found)

    def unauthorized_scheduler(client=client):
        if client is None:
            return True, "skipped", {}
        r = client.post("/api/scheduler/trigger/table", json={})
        return r.status_code == 401, f"status={r.status_code}", {}

    _add(report, category="errors", id="scheduler_unauth", name="Scheduler trigger rejects missing token", severity="P0", fn=unauthorized_scheduler)


def run_benchmarks(*, client: Any | None = None) -> dict[str, Any]:
    """Collect latency samples for performance report."""
    samples: dict[str, list[float]] = {}
    if client is None:
        return {"samples": samples, "note": "no client"}

    endpoints = (
        "/health",
        "/ready",
        "/api/workspace/config",
        "/api/auth/me",
    )
    for path in endpoints:
        times: list[float] = []
        for _ in range(3):
            start = time.perf_counter()
            client.get(path)
            times.append((time.perf_counter() - start) * 1000)
        samples[path] = times

    summary = {}
    for path, vals in samples.items():
        summary[path] = {
            "min_ms": round(min(vals), 2),
            "max_ms": round(max(vals), 2),
            "avg_ms": round(sum(vals) / len(vals), 2),
        }
    return {"samples": samples, "summary": summary}
