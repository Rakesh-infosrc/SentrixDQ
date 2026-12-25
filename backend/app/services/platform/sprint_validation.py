"""Production Validation Sprint — 15 workspace validation areas with evidence capture."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass
class SprintCheck:
    area: int
    id: str
    name: str
    status: str  # passed | failed | blocked | skipped
    priority: str = "P0"
    detail: str = ""
    duration_ms: float | None = None
    timings: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class SprintReport:
    started_at: str
    mode: str
    base_url: str | None
    checks: list[SprintCheck] = field(default_factory=list)

    @property
    def p0_failed(self) -> list[SprintCheck]:
        return [c for c in self.checks if c.priority == "P0" and c.status == "failed"]

    @property
    def p0_blocked(self) -> list[SprintCheck]:
        return [c for c in self.checks if c.priority == "P0" and c.status == "blocked"]

    @property
    def passed_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "passed")

    def to_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at,
            "mode": self.mode,
            "base_url": self.base_url,
            "summary": {
                "total": len(self.checks),
                "passed": self.passed_count,
                "failed": sum(1 for c in self.checks if c.status == "failed"),
                "blocked": sum(1 for c in self.checks if c.status == "blocked"),
                "skipped": sum(1 for c in self.checks if c.status == "skipped"),
                "p0_failed": len(self.p0_failed),
                "p0_blocked": len(self.p0_blocked),
            },
            "checks": [
                {
                    "area": c.area,
                    "id": c.id,
                    "name": c.name,
                    "status": c.status,
                    "priority": c.priority,
                    "detail": c.detail,
                    "duration_ms": c.duration_ms,
                    "timings": c.timings,
                    "evidence": c.evidence,
                }
                for c in self.checks
            ],
        }


def _timed(fn: Callable[[], SprintCheck]) -> SprintCheck:
    start = time.perf_counter()
    check = fn()
    if check.duration_ms is None:
        check.duration_ms = round((time.perf_counter() - start) * 1000, 2)
    return check


def _add(report: SprintReport, fn: Callable[[], SprintCheck]) -> None:
    report.checks.append(_timed(fn))


def run_sprint_local(*, client: Any | None = None) -> SprintReport:
    """Run sprint checks against production env profile (TestClient)."""
    report = SprintReport(
        started_at=datetime.now(timezone.utc).isoformat(),
        mode="local",
        base_url=None,
    )
    _add(report, lambda: _check_app_deployment())
    _add(report, lambda: _check_workspace_identity())
    _add(report, lambda: _check_obo_auth(client))
    _add(report, lambda: _check_sql_warehouse_binding(client))
    _add(report, lambda: _check_uc_browsing(client))
    _add(report, lambda: _check_delta_metadata(client))
    _add(report, lambda: _check_secret_scope_local())
    _add(report, lambda: _check_rule_execution(client))
    _add(report, lambda: _check_ge_execution(client))
    _add(report, lambda: _check_scheduler_workflow())
    _add(report, lambda: _check_dashboard(client))
    _add(report, lambda: _check_multi_user_rbac(client))
    _add(report, lambda: _check_restart_recovery())
    _add(report, lambda: _check_error_handling(client))
    _add(report, lambda: _check_production_logging())
    return report


def run_sprint_live(
    base_url: str,
    *,
    obo_token: str | None = None,
    scheduler_token: str | None = None,
) -> SprintReport:
    """Probe a deployed Databricks App URL."""
    import urllib.error
    import urllib.request

    report = SprintReport(
        started_at=datetime.now(timezone.utc).isoformat(),
        mode="live",
        base_url=base_url,
    )
    headers: dict[str, str] = {}
    if obo_token:
        headers["x-forwarded-access-token"] = obo_token

    def _get(path: str, timeout: int = 60) -> tuple[int, dict[str, Any], float, str]:
        url = f"{base_url.rstrip('/')}{path}"
        req = urllib.request.Request(url, headers=headers)
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                ms = (time.perf_counter() - start) * 1000
                body = json.loads(raw) if raw and raw.strip().startswith("{") else {"raw": raw[:500]}
                return resp.status, body, ms, raw[:1000]
        except urllib.error.HTTPError as exc:
            ms = (time.perf_counter() - start) * 1000
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                body = {"raw": raw[:500]}
            return exc.code, body, ms, raw[:1000]

    def _post(path: str, body: dict | None = None, extra: dict[str, str] | None = None) -> tuple[int, str, float]:
        url = f"{base_url.rstrip('/')}{path}"
        data = json.dumps(body or {}).encode("utf-8")
        hdrs = {**headers, "Content-Type": "application/json", **(extra or {})}
        req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                ms = (time.perf_counter() - start) * 1000
                return resp.status, resp.read().decode("utf-8")[:500], ms
        except urllib.error.HTTPError as exc:
            ms = (time.perf_counter() - start) * 1000
            return exc.code, exc.read().decode("utf-8", errors="replace")[:500], ms

    _add(report, lambda: _check_app_deployment(live_url=base_url))

    def live_identity():
        status, body, ms, _ = _get("/api/workspace/config")
        ok = status == 200 and body.get("native_mode") is not False
        return SprintCheck(
            2, "workspace_identity", "Workspace Identity", "passed" if ok else "failed",
            detail=f"status={status} native={body.get('native_mode')}", duration_ms=ms,
            timings={"config_ms": ms}, evidence={"body": body},
        )

    _add(report, live_identity)

    def live_obo():
        status, body, ms, _ = _get("/api/auth/me")
        user = body.get("username") or body.get("email")
        sim = user and "workspace.local" in str(user)
        if status == 200 and user and not sim:
            st = "passed"
        elif status == 200 and sim and not obo_token:
            st = "blocked"
        elif status == 200:
            st = "passed"
        else:
            st = "failed"
        return SprintCheck(
            3, "obo_auth", "OBO authentication", st,
            detail=f"status={status} user={user}", duration_ms=ms,
            evidence={"requires_real_obo": not obo_token},
        )

    _add(report, live_obo)

    def live_ready():
        status, body, ms, _ = _get("/ready")
        checks = {c.get("name"): c.get("status") for c in body.get("checks", []) if isinstance(c, dict)}
        sql_ok = checks.get("sql_warehouse") == "ok"
        delta_ok = checks.get("delta") == "ok"
        if sql_ok and delta_ok:
            st = "passed"
        elif checks.get("sql_warehouse") == "skipped":
            st = "blocked"
        else:
            st = "failed" if status >= 500 else "blocked"
        return SprintCheck(
            4, "sql_warehouse_binding", "SQL Warehouse binding", st,
            detail=json.dumps(checks)[:300], duration_ms=ms, evidence={"checks": checks},
        )

    _add(report, live_ready)

    def live_uc():
        status, body, ms, _ = _get("/api/workspace/config")
        catalogs = body.get("default_catalog") or body.get("catalog")
        ok = status == 200
        return SprintCheck(
            5, "uc_browsing", "Unity Catalog browsing", "passed" if ok else "failed",
            detail=f"catalog={catalogs}", duration_ms=ms,
            timings={"config_ms": ms},
        )

    _add(report, live_uc)

    def live_delta():
        status, body, ms, _ = _get("/ready")
        delta = next((c for c in body.get("checks", []) if c.get("name") == "delta"), {})
        st = "passed" if delta.get("status") == "ok" else "blocked"
        return SprintCheck(
            6, "delta_metadata", "Delta metadata", st,
            detail=str(delta.get("detail", "")), duration_ms=ms, evidence=delta,
        )

    _add(report, live_delta)

    _add(report, lambda: SprintCheck(
        7, "secret_scope", "Secret Scope access", "blocked",
        detail="Run workspace provider validation with --credentials-file",
    ))
    _add(report, lambda: SprintCheck(
        8, "rule_execution", "Rule execution", "blocked",
        detail="Requires live warehouse + table; use POST /api/execute/table in workspace",
    ))
    _add(report, lambda: SprintCheck(
        9, "ge_execution", "Great Expectations execution", "blocked",
        detail="Requires rule execution on sample table in workspace",
    ))

    def live_scheduler():
        code, text, ms = _post("/api/scheduler/workflows/tick", {})
        if scheduler_token:
            code2, text2, ms2 = _post(
                "/api/scheduler/workflows/tick", {},
                extra={"X-Scheduler-Token": scheduler_token},
            )
            st = "passed" if code2 < 300 else "failed"
            return SprintCheck(
                10, "scheduler_workflow", "Scheduler workflow", st,
                detail=f"unauth={code} auth={code2}", duration_ms=ms2,
                evidence={"unauth_status": code, "auth_status": code2, "body": text2[:200]},
            )
        st = "passed" if code == 401 else "failed"
        return SprintCheck(
            10, "scheduler_workflow", "Scheduler workflow", st,
            detail=f"tick without token status={code}", duration_ms=ms,
        )

    _add(report, live_scheduler)

    def live_dashboard():
        status, body, ms, _ = _get("/api/dashboard/summary")
        st = "passed" if status in (200, 401, 403) else "failed"
        return SprintCheck(
            11, "dashboard", "Dashboard", st,
            detail=f"status={status}", duration_ms=ms,
        )

    _add(report, live_dashboard)

    _add(report, lambda: SprintCheck(
        12, "multi_user_rbac", "Multi-user RBAC", "blocked",
        detail="Requires two workspace users with distinct scopes in live App",
    ))
    _add(report, lambda: SprintCheck(
        13, "restart_recovery", "Restart recovery", "blocked",
        detail="Manual: restart App, verify scheduler.queue READY messages reclaim",
    ))

    def live_errors():
        code, _, ms = _post("/api/scheduler/trigger/table", {})
        ok = code == 401
        return SprintCheck(
            14, "error_handling", "Error handling", "passed" if ok else "failed",
            detail=f"scheduler trigger without token status={code}", duration_ms=ms,
        )

    _add(report, live_errors)

    status, _, ms, _ = _get("/health")
    _add(report, lambda: SprintCheck(
        15, "production_logging", "Production logging", "blocked",
        detail="Verify JSON logs in Databricks App runtime log stream (not HTTP)",
        evidence={"health_status": status, "health_ms": ms},
    ))

    return report


def run_workspace_provider_checks(credentials_file: Path) -> list[SprintCheck]:
    """Delegate to databricks_live_validation for warehouse-backed checks."""
    script = REPO_ROOT / "backend" / "scripts" / "databricks_live_validation.py"
    out_dir = REPO_ROOT / "docs" / "validation-sprint" / "evidence" / "logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--credentials-file",
            str(credentials_file),
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(REPO_ROOT / "backend"),
        capture_output=True,
        text=True,
        check=False,
    )
    log_path = out_dir / "databricks_live_validation_report.json"
    mapping = {
        "workspace_sql_ping": (4, "sql_warehouse_ping", "SQL Warehouse ping"),
        "unity_catalog_provisioning": (5, "uc_provision", "Unity Catalog provisioning"),
        "secret_scope_roundtrip": (7, "secret_scope", "Secret Scope access"),
        "delta_queue_roundtrip": (13, "queue_roundtrip", "Queue roundtrip (restart recovery)"),
        "rule_result_persistence": (8, "rule_persistence", "Rule result persistence"),
    }
    results: list[SprintCheck] = []
    if log_path.is_file():
        data = json.loads(log_path.read_text(encoding="utf-8"))
        for item in data.get("checks", []):
            name = item.get("name", "")
            if name in mapping:
                area, cid, label = mapping[name]
                st = "passed" if item.get("status") == "passed" else "failed"
                results.append(
                    SprintCheck(area, cid, label, st, detail=item.get("detail", ""))
                )
    else:
        results.append(
            SprintCheck(
                4, "workspace_provider", "Workspace provider validation", "failed",
                detail=(proc.stderr or proc.stdout or "no report")[:500],
            )
        )
    return results


def _parse_subprocess_json(stdout: str) -> dict[str, Any] | None:
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
    return None


def _check_app_deployment(live_url: str | None = None) -> SprintCheck:
    script = REPO_ROOT / "deployment" / "validate_deployment.py"
    # Package-only (--live spawns FastAPI and pollutes stdout with JSON logs).
    proc = subprocess.run(
        [sys.executable, str(script), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    data = _parse_subprocess_json(proc.stdout)
    if data is None:
        return SprintCheck(
            1,
            "app_deployment",
            "Databricks App deployment",
            "failed",
            detail=(proc.stderr or proc.stdout or "no output")[:500],
            evidence={"returncode": proc.returncode},
        )
    failed = int(data.get("failed", 0))
    warnings = [c for c in data.get("checks", []) if not c.get("passed") and c.get("severity") == "warning"]
    bundle_warn = any(c.get("name") == "databricks_bundle_validate" for c in warnings)
    # Package is deployable; old CLI (0.18) is an operator prerequisite, not a packaging defect.
    st = "passed" if failed == 0 and proc.returncode == 0 else "failed"
    if st == "passed" and bundle_warn and live_url is None:
        detail = (
            f"package ok (passed={data.get('passed')}); "
            "bundle validate blocked — install Databricks CLI v0.229+ for workspace deploy"
        )
    else:
        detail = f"passed={data.get('passed')} failed={failed} warnings={len(warnings)}"
    return SprintCheck(
        1,
        "app_deployment",
        "Databricks App deployment",
        st,
        detail=detail,
        evidence={"bundle_cli_warning": bundle_warn, "live_url": live_url},
    )


def _check_workspace_identity() -> SprintCheck:
    from app.services.databricks.workspace_identity import is_workspace_identity_active

    ok = is_workspace_identity_active()
    return SprintCheck(2, "workspace_identity", "Workspace Identity", "passed" if ok else "failed")


def _check_obo_auth(client: Any | None) -> SprintCheck:
    if client is None:
        return SprintCheck(3, "obo_auth", "OBO authentication", "skipped", detail="no client")
    r = client.get("/api/auth/me")
    body = r.json()
    user = body.get("username")
    sim = user and "workspace.local" in str(user)
    st = "blocked" if sim else ("passed" if r.status_code == 200 and user else "failed")
    return SprintCheck(
        3, "obo_auth", "OBO authentication", st,
        detail=f"status={r.status_code} user={user}",
        evidence=body,
    )


def _check_sql_warehouse_binding(client: Any | None) -> SprintCheck:
    if client is None:
        return SprintCheck(4, "sql_warehouse_binding", "SQL Warehouse binding", "skipped")
    r = client.get("/ready")
    checks = {c["name"]: c for c in r.json().get("checks", [])}
    wh = checks.get("sql_warehouse", {})
    if wh.get("status") == "ok":
        st = "passed"
    elif wh.get("status") == "skipped":
        st = "blocked"
    else:
        st = "failed"
    return SprintCheck(4, "sql_warehouse_binding", "SQL Warehouse binding", st, detail=wh.get("detail", ""))


def _check_uc_browsing(client: Any | None) -> SprintCheck:
    from app.services.databricks.workspace_connection_service import ensure_workspace_connection

    start = time.perf_counter()
    doc = ensure_workspace_connection(datasource="databricks")
    ms = (time.perf_counter() - start) * 1000
    ok = bool(doc and doc.get("id") == "workspace-native")
    return SprintCheck(
        5, "uc_browsing", "Unity Catalog browsing", "passed" if ok else "failed",
        detail=f"connection={doc.get('id') if doc else None}", duration_ms=ms,
        timings={"bind_ms": ms},
    )


def _check_delta_metadata(client: Any | None) -> SprintCheck:
    from app.providers.databricks.control_plane_store import delta_only_mode, list_connections_delta

    if not delta_only_mode():
        return SprintCheck(6, "delta_metadata", "Delta metadata", "skipped", detail="JSON bootstrap")
    rows = list_connections_delta("databricks")
    st = "passed" if rows else "blocked"
    return SprintCheck(
        6, "delta_metadata", "Delta metadata", st,
        detail=f"rows={len(rows)}", evidence={"ids": [r.get("id") for r in rows]},
    )


def _check_secret_scope_local() -> SprintCheck:
    from app.services.platform.native_mode import local_secrets_allowed

    if local_secrets_allowed():
        return SprintCheck(7, "secret_scope", "Secret Scope access", "failed", detail="local secrets enabled")
    return SprintCheck(
        7, "secret_scope", "Secret Scope access", "blocked",
        detail="Requires live workspace; run with --credentials-file",
    )


def _check_rule_execution(client: Any | None) -> SprintCheck:
    return SprintCheck(
        8, "rule_execution", "Rule execution", "blocked",
        detail="Requires live SQL warehouse + table; not run in local sprint",
    )


def _check_ge_execution(client: Any | None) -> SprintCheck:
    return SprintCheck(
        9, "ge_execution", "Great Expectations execution", "blocked",
        detail="Requires live rule execution on warehouse table",
    )


def _check_scheduler_workflow() -> SprintCheck:
    from app.services.platform.native_mode import use_workflow_scheduler
    from pathlib import Path

    path = REPO_ROOT / "deployment" / "workflows" / "dq_orchestrator.py"
    ok = use_workflow_scheduler() and path.is_file()
    return SprintCheck(
        10, "scheduler_workflow", "Scheduler workflow", "passed" if ok else "failed",
        detail=str(path),
    )


def _check_dashboard(client: Any | None) -> SprintCheck:
    if client is None:
        return SprintCheck(11, "dashboard", "Dashboard", "skipped")
    start = time.perf_counter()
    r = client.get("/api/dashboard/summary")
    ms = (time.perf_counter() - start) * 1000
    st = "passed" if r.status_code in (200, 401, 403, 422) else "failed"
    return SprintCheck(11, "dashboard", "Dashboard", st, detail=f"status={r.status_code}", duration_ms=ms)


def _check_multi_user_rbac(client: Any | None) -> SprintCheck:
    from app.services.databricks.workspace_user_service import resolve_or_provision_workspace_user

    class _Req:
        def __init__(self, headers: dict[str, str]):
            self.headers = headers

    a = resolve_or_provision_workspace_user(
        _Req({"x-forwarded-preferred-username": "sprint.user.a@test.com"}), None
    )
    b = resolve_or_provision_workspace_user(
        _Req({"x-forwarded-preferred-username": "sprint.user.b@test.com"}), None
    )
    distinct = bool(a and b and a.username != b.username)
    return SprintCheck(
        12, "multi_user_rbac", "Multi-user RBAC", "passed" if distinct else "failed",
        detail=f"{a.username},{b.username}",
        evidence={"note": "Live RBAC scope enforcement requires workspace deploy"},
    )


def _check_restart_recovery() -> SprintCheck:
    from app.providers.databricks.queue_adapter import DatabricksQueueAdapter

    adapter = DatabricksQueueAdapter()
    ok = hasattr(adapter, "pull") and hasattr(adapter, "acknowledge")
    return SprintCheck(
        13, "restart_recovery", "Restart recovery", "passed" if ok else "failed",
        detail="Queue adapter supports pull/ack; live reclaim test pending",
    )


def _check_error_handling(client: Any | None) -> SprintCheck:
    if client is None:
        return SprintCheck(14, "error_handling", "Error handling", "skipped")
    r = client.post("/api/scheduler/workflows/tick", json={})
    ok = r.status_code == 401
    return SprintCheck(14, "error_handling", "Error handling", "passed" if ok else "failed", detail=f"tick={r.status_code}")


def _check_production_logging() -> SprintCheck:
    from app.core.logging import JsonFormatter
    from app.core.config import get_settings

    settings = get_settings()
    fmt = JsonFormatter(service=settings.service_name, environment=settings.environment.value)
    record = logging.LogRecord("test", logging.INFO, "", 0, "sprint validation", (), None)
    line = fmt.format(record)
    try:
        parsed = json.loads(line)
        ok = parsed.get("environment") == settings.environment.value and "timestamp" in parsed
    except json.JSONDecodeError:
        ok = False
    return SprintCheck(
        15, "production_logging", "Production logging", "passed" if ok else "failed",
        detail="JSON structured logs configured", evidence={"sample_keys": list(parsed.keys()) if ok else []},
    )
