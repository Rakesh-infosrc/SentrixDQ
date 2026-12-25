"""Live Databricks provider validation harness.

This script intentionally validates the Databricks platform provider as an
integration target. It uses per-connection Databricks credentials supplied by
the operator, not Databricks credentials stored in ``.env``. It never prints
secret values. It exits with:

- 0 when all selected live checks pass
- 2 when required Databricks connection credential values are missing
- 1 when live checks run and at least one check fails
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from dotenv import load_dotenv


REQUIRED_CREDENTIAL_FIELDS = ("server_hostname", "http_path", "access_token")


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str = ""


@dataclass
class ValidationReport:
    started_at: str
    catalog: str
    checks: list[CheckResult] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.checks.append(CheckResult(name=name, status=status, detail=detail))

    @property
    def failed(self) -> bool:
        return any(c.status == "failed" for c in self.checks)

    @property
    def blocked(self) -> bool:
        return any(c.status == "blocked" for c in self.checks)

    @property
    def overall(self) -> str:
        if self.failed:
            return "failed"
        if self.blocked:
            return "blocked"
        return "passed"

    def to_dict(self) -> dict[str, object]:
        return {
            "started_at": self.started_at,
            "catalog": self.catalog,
            "checks": [c.__dict__ for c in self.checks],
        }


def _safe_detail(exc: Exception) -> str:
    text = str(exc)
    token = os.getenv("DATABRICKS_TOKEN")
    if token:
        text = text.replace(token, "[REDACTED]")
    return text[:1000]


def _load_connection_credentials(path: Path | None) -> dict[str, object]:
    if not path:
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        return {}
    if "host" in raw and "server_hostname" not in raw:
        raw["server_hostname"] = raw["host"]
    if "token" in raw and "access_token" not in raw:
        raw["access_token"] = raw["token"]
    return raw


def _missing_credentials(credentials: dict[str, object]) -> list[str]:
    return [key for key in REQUIRED_CREDENTIAL_FIELDS if not credentials.get(key)]


def _validation_catalog(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_validation_{stamp}"


def _write_outputs(report: ValidationReport, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "databricks_live_validation_report.json"
    md_path = output_dir / "DATABRICKS_LIVE_VALIDATION_REPORT.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    lines = [
        "# Databricks Live Validation Report",
        "",
        f"- Started at: `{report.started_at}`",
        f"- Catalog: `{report.catalog}`",
        f"- Overall: `{report.overall}`",
        "",
        "## Checks",
        "",
    ]
    for check in report.checks:
        detail = f" — {check.detail}" if check.detail else ""
        lines.append(f"- `{check.status}` `{check.name}`{detail}")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_validation(args: argparse.Namespace) -> int:
    load_dotenv(args.env_file)
    credentials = _load_connection_credentials(args.credentials_file)
    missing = _missing_credentials(credentials)
    prefix = os.getenv("DATABRICKS_DQ_CATALOG_PREFIX", "dq")
    catalog = args.catalog or os.getenv("DATABRICKS_DQ_CATALOG") or _validation_catalog(prefix)
    report = ValidationReport(
        started_at=datetime.now(timezone.utc).isoformat(),
        catalog=catalog,
    )

    if missing:
        report.add(
            "connection_credentials_preflight",
            "blocked",
            "Missing required Databricks connection credential fields: " + ", ".join(missing),
        )
        _write_outputs(report, args.output_dir)
        return 2

    os.environ["PLATFORM"] = "databricks"
    # Runtime-only fallback so provider adapters can be validated without writing
    # workspace credentials to .env.
    os.environ["DATABRICKS_HOST"] = str(credentials["server_hostname"])
    os.environ["DATABRICKS_HTTP_PATH"] = str(credentials["http_path"])
    os.environ["DATABRICKS_TOKEN"] = str(credentials["access_token"])
    os.environ["DATABRICKS_DQ_CATALOG"] = catalog

    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings
    from app.platform.factory import clear_platform_container_cache, get_platform_container
    from app.providers.databricks.provisioner import DatabricksProvisioner
    from app.providers.databricks.sql_client import DatabricksSqlClient

    get_settings.cache_clear()
    get_databricks_settings.cache_clear()
    clear_platform_container_cache()

    client = DatabricksSqlClient()
    provisioner = DatabricksProvisioner(client=client)

    try:
        assert provisioner.validate_workspace_access()
        report.add("workspace_sql_ping", "passed")
    except Exception as exc:
        report.add("workspace_sql_ping", "failed", _safe_detail(exc))
        _write_outputs(report, args.output_dir)
        return 1

    try:
        result = provisioner.provision_catalog(catalog, managed_location=args.s3_root)
        report.add(
            "unity_catalog_provisioning",
            "passed",
            f"schemas={result.schemas_created}, tables={result.tables_created}, volumes={result.volumes_created}",
        )
    except Exception as exc:
        report.add("unity_catalog_provisioning", "failed", _safe_detail(exc))
        _write_outputs(report, args.output_dir)
        return 1

    container = get_platform_container()

    try:
        meta = container.secrets.save_secret(
            "databricks_validation",
            {"access_token": "validation-token-placeholder", "host": "validation"},
            connection_id="validation-connection",
        )
        loaded = container.secrets.load_secret("databricks_validation", connection_id="validation-connection")
        assert loaded and loaded.get("host") == "validation"
        container.secrets.delete_secret("databricks_validation", connection_id="validation-connection")
        report.add("secret_scope_roundtrip", "passed", str(meta.get("name", "")))
    except Exception as exc:
        report.add("secret_scope_roundtrip", "failed", _safe_detail(exc))

    try:
        queue = container.queue
        message_id = queue.publish("scheduler", {"validation": True}, attributes={"kind": "validation"})
        messages = queue.pull("scheduler", max_messages=1, timeout_sec=5.0)
        assert message_id and messages
        messages[0].ack()
        report.add("delta_queue_roundtrip", "passed", f"message_id={message_id}")
    except Exception as exc:
        report.add("delta_queue_roundtrip", "failed", _safe_detail(exc))

    try:
        blob = container.blob_store
        uri = blob.put_bytes("validation/artifact.json", b'{"ok":true}', content_type="application/json")
        body = blob.get_bytes("validation/artifact.json")
        assert body == b'{"ok":true}'
        blob.delete("validation/artifact.json")
        report.add("uc_volume_artifact_roundtrip", "passed", uri)
    except Exception as exc:
        report.add("uc_volume_artifact_roundtrip", "failed", _safe_detail(exc))

    try:
        rr = SimpleNamespace(
            execution_id=str(uuid4()),
            datasource="databricks",
            table_name="validation.table",
            connection_id="validation-connection",
            rule_id="validation-rule",
            expectation="expect_column_values_to_not_be_null",
            status="PASS",
            expected_value=None,
            actual_value=None,
            unexpected_count=0,
            total_count=1,
            execution_ts=datetime.now(timezone.utc),
            execution_duration_ms=1.0,
            sample_failed_rows_uri=None,
            details_json={"validation": True},
        )
        container.legacy_rule_results_store.save_rule_result(rr)
        fetched = container.legacy_rule_results_store.fetch_latest_rule_result(
            "databricks",
            "validation.table",
            "validation-rule",
        )
        assert fetched and fetched.get("status") == "PASS"
        report.add("rule_result_persistence", "passed")
    except Exception as exc:
        report.add("rule_result_persistence", "failed", _safe_detail(exc))

    try:
        repo = container.repositories.snapshots
        repo.materialize_kpi_context_snapshot(
            "validation-user",
            "validation-scope",
            "DEV",
            {"ok": True},
        )
        snap = repo.get_kpi_context_snapshot("validation-user", "validation-scope")
        assert snap and snap.get("payload", {}).get("ok") is True
        report.add("snapshot_persistence", "passed")
    except Exception as exc:
        report.add("snapshot_persistence", "failed", _safe_detail(exc))

    try:
        from app.domain.auth_models import AuditLog

        container.repositories.users.log_activity(
            AuditLog(
                username="validation",
                action="VALIDATION",
                object_type="DATABRICKS_PROVIDER",
                object_id=catalog,
                details="Live validation audit log",
            )
        )
        report.add("audit_logging", "passed")
    except Exception as exc:
        report.add("audit_logging", "failed", _safe_detail(exc))

    if args.cleanup:
        try:
            client.execute(f"DROP CATALOG IF EXISTS `{catalog}` CASCADE")
            report.add("cleanup_catalog", "passed")
        except Exception as exc:
            report.add("cleanup_catalog", "failed", _safe_detail(exc))

    _write_outputs(report, args.output_dir)
    return 1 if report.failed else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate Databricks-native platform provider live.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output-dir", type=Path, default=Path("../docs"))
    parser.add_argument(
        "--credentials-file",
        type=Path,
        default=None,
        help="JSON file with server_hostname/host, http_path, and access_token/token for an isolated validation connection.",
    )
    parser.add_argument("--catalog", default=None)
    parser.add_argument("--s3-root", default=None)
    parser.add_argument("--cleanup", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(run_validation(parse_args()))
