"""Validate custom S3 storage prerequisites before DQ catalog provisioning."""

from __future__ import annotations

import re
from typing import Any

from app.providers.databricks.provisioner import catalog_name_for_connection
from app.providers.databricks.sql_client import DatabricksSqlClient, quote_identifier

_S3_ROOT_RE = re.compile(r"^s3://[a-z0-9][a-z0-9.\-_]{1,61}[a-z0-9](/.*)?$", re.IGNORECASE)


def _describe_extended_map(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Parse DESCRIBE CATALOG/TABLE EXTENDED key-value rows from Databricks SQL."""
    if not rows:
        return {}
    sample = rows[0]
    name_col: str | None = None
    value_col: str | None = None
    for col in sample.keys():
        lowered = str(col).lower()
        if lowered in ("info_name", "key", "name", "col_name"):
            name_col = col
        elif lowered in ("info_value", "value", "data_type"):
            value_col = col
    if not name_col or not value_col:
        return {}
    out: dict[str, str] = {}
    for row in rows:
        name = str(row.get(name_col) or "").strip()
        if not name:
            continue
        out[name.lower()] = str(row.get(value_col) or "").strip()
    return out


def read_catalog_storage_root(client: DatabricksSqlClient, catalog: str) -> str | None:
    rows = client.fetch_all(f"DESCRIBE CATALOG EXTENDED {quote_identifier(catalog)}")
    parsed = _describe_extended_map(rows)
    for key in ("storage root", "storage_root", "location"):
        if key in parsed and parsed[key]:
            return parsed[key]
    return None


def read_table_storage_location(
    client: DatabricksSqlClient,
    catalog: str,
    schema: str,
    table: str,
) -> str | None:
    fqn = quote_identifier(f"{catalog}.{schema}.{table}")
    rows = client.fetch_all(f"DESCRIBE TABLE EXTENDED {fqn}")
    parsed = _describe_extended_map(rows)
    for key in ("location", "table location", "storage location"):
        if key in parsed and parsed[key]:
            return parsed[key]
    return None


def confirm_provisioned_catalog_storage(
    credentials: dict[str, Any],
    *,
    catalog_name: str,
    expected_s3_root: str,
    sample_schema: str = "control",
    sample_table: str = "connections",
) -> dict[str, Any]:
    """
    After provisioning, confirm the DQ catalog and a sample Delta table live under expected S3.
    """
    normalized = normalize_s3_root(expected_s3_root)
    host = credentials.get("server_hostname") or credentials.get("host")
    http_path = credentials.get("http_path")
    token = credentials.get("access_token") or credentials.get("token")
    client = DatabricksSqlClient(
        server_hostname=str(host or ""),
        http_path=str(http_path or ""),
        access_token=str(token or ""),
    )
    stages: list[dict[str, Any]] = []

    try:
        catalog_root = read_catalog_storage_root(client, catalog_name)
    except Exception as exc:
        detail = str(exc)[:500]
        stages.append(
            _stage(
                "storage_confirm",
                "Confirm Delta tables on custom S3",
                "failed",
                detail=f"Could not read catalog storage: {detail}",
            )
        )
        return {"ok": False, "message": detail, "stages": stages}

    if not catalog_root:
        stages.append(
            _stage(
                "storage_confirm",
                "Confirm Delta tables on custom S3",
                "failed",
                detail="Catalog has no Storage Root in DESCRIBE CATALOG EXTENDED",
            )
        )
        return {
            "ok": False,
            "message": "Could not determine catalog storage location.",
            "stages": stages,
        }

    catalog_ok = _location_covers_path(normalized, catalog_root) or catalog_root.startswith(
        normalized.rstrip("/")
    )
    if not catalog_ok:
        stages.append(
            _stage(
                "storage_confirm",
                "Confirm Delta tables on custom S3",
                "failed",
                detail=f"Catalog storage root is {catalog_root}, expected under {normalized}",
            )
        )
        return {
            "ok": False,
            "message": f"Catalog is not on {normalized} (actual: {catalog_root}).",
            "stages": stages,
            "catalog_storage_root": catalog_root,
        }

    table_location: str | None = None
    try:
        table_location = read_table_storage_location(
            client, catalog_name, sample_schema, sample_table
        )
    except Exception:
        table_location = None

    detail_parts = [f"Catalog → {catalog_root}"]
    if table_location:
        table_ok = table_location.lower().startswith("s3://") and normalized.rstrip("/") in table_location
        detail_parts.append(f"Table `{sample_schema}.{sample_table}` → {table_location}")
        if not table_ok:
            stages.append(
                _stage(
                    "storage_confirm",
                    "Confirm Delta tables on custom S3",
                    "warning",
                    detail="; ".join(detail_parts),
                )
            )
            return {
                "ok": True,
                "message": "Catalog on custom S3; sample table location could not be fully verified.",
                "stages": stages,
                "catalog_storage_root": catalog_root,
                "sample_table_location": table_location,
            }

    stages.append(
        _stage(
            "storage_confirm",
            "Confirm Delta tables on custom S3",
            "passed",
            detail="; ".join(detail_parts),
        )
    )
    return {
        "ok": True,
        "message": "DQ catalog and Delta tables are on the configured S3 path.",
        "stages": stages,
        "catalog_storage_root": catalog_root,
        "sample_table_location": table_location,
    }


def normalize_s3_root(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValueError("S3 root cannot be empty.")
    if not value.lower().startswith("s3://"):
        raise ValueError("S3 root must start with s3://")
    if not value.endswith("/"):
        value += "/"
    return value


def _stage(
    stage_id: str,
    label: str,
    status: str,
    *,
    detail: str | None = None,
) -> dict[str, Any]:
    return {
        "id": stage_id,
        "label": label,
        "status": status,
        "detail": detail,
    }


def _remediation(
    title: str,
    steps: list[str],
    *,
    failed_stage: str,
) -> dict[str, Any]:
    return {
        "title": title,
        "steps": steps,
        "failed_stage": failed_stage,
    }


def classify_storage_error(message: str) -> dict[str, Any]:
    upper = (message or "").upper()
    if "EXTERNAL_LOCATION_DOES_NOT_EXIST" in upper or (
        "EXTERNAL LOCATION" in upper and "DOES NOT EXIST" in upper
    ):
        return _remediation(
            "Unity Catalog external location is missing",
            [
                "In your Databricks workspace go to Catalog → External Data → External locations.",
                "Create a location with URL covering your S3 root (e.g. s3://your-bucket/dq-demo/).",
                "Link it to a storage credential that uses your IAM role ARN.",
                "Grant your user CREATE MANAGED STORAGE on that external location.",
            ],
            failed_stage="external_location",
        )
    if "PATH DOES NOT EXIST" in upper or "PATH DOES NOT EXIST" in message:
        return _remediation(
            "S3 folder path does not exist",
            [
                "Open AWS S3 and create the folder prefix inside your bucket (e.g. dq-demo/).",
                "Retry Verify & provision backend after the folder exists.",
            ],
            failed_stage="external_location",
        )
    if "ASSUME ROLE" in upper or "NOT AUTHORIZED" in upper or "ACCESSDENIED" in upper:
        return _remediation(
            "IAM role or trust policy issue",
            [
                "In AWS IAM, update the role trust policy with Databricks Unity Catalog principal and self-assume.",
                "Use the External ID shown on the Databricks storage credential (not the account ID).",
                "Attach inline S3 permissions for your bucket prefix (Get/Put/Delete/List).",
                "Validate the storage credential in Databricks before creating the external location.",
            ],
            failed_stage="storage_probe",
        )
    if "CREATE CATALOG" in upper and "METASTORE" in upper:
        return _remediation(
            "Missing Metastore CREATE CATALOG privilege",
            [
                "This principal does not have CREATE CATALOG on the Unity Catalog Metastore.",
                "Pre-create the control catalog as a Metastore Admin and grant ALL PRIVILEGES on it to this principal, or grant CREATE CATALOG ON METASTORE.",
            ],
            failed_stage="provision",
        )
    if "CREATE MANAGED STORAGE" in upper or "PERMISSION" in upper:
        return _remediation(
            "Missing Unity Catalog grants",
            [
                "Grant USE CREDENTIAL on your storage credential to your Databricks user.",
                "Grant CREATE MANAGED STORAGE on the external location to your Databricks user.",
            ],
            failed_stage="storage_probe",
        )
    return _remediation(
        "Custom S3 storage setup incomplete",
        [
            "Confirm storage credential, external location, IAM role, and S3 bucket policy are configured.",
            "Run the dry-run SQL: CREATE CATALOG ... MANAGED LOCATION 'your-s3-path' in the workspace.",
            "See the setup guide in docs or ask your cloud admin.",
        ],
        failed_stage="storage_probe",
    )


def _location_covers_path(location_url: str, target_root: str) -> bool:
    loc = normalize_s3_root(location_url)
    tgt = normalize_s3_root(target_root)
    return tgt.startswith(loc)


def _find_external_location(rows: list[dict[str, Any]], s3_root: str) -> dict[str, Any] | None:
    for row in rows:
        url = str(row.get("url") or row.get("URL") or "").strip()
        if url and _location_covers_path(url, s3_root):
            return row
    return None


def validate_databricks_storage(
    credentials: dict[str, Any],
    s3_root: str,
    *,
    connection_id: str,
    run_probe: bool = True,
) -> dict[str, Any]:
    """
    Validate custom S3 storage via Unity Catalog.

    Returns dict with keys: ok, message, stages, remediation (optional), s3_root.
    """
    stages: list[dict[str, Any]] = []

    try:
        normalized = normalize_s3_root(s3_root)
    except ValueError as exc:
        stages.append(_stage("s3_format", "S3 path format", "failed", detail=str(exc)))
        return {
            "ok": False,
            "message": str(exc),
            "stages": stages,
            "remediation": _remediation(
                "Invalid S3 path",
                [
                    "Use format: s3://bucket-name/prefix/ (must start with s3:// and end with /).",
                    "Example: s3://dq-demo-dq-results/dq-demo/",
                ],
                failed_stage="s3_format",
            ),
            "s3_root": s3_root,
        }

    if not _S3_ROOT_RE.match(normalized.rstrip("/")):
        detail = "Bucket name or path format is invalid."
        stages.append(_stage("s3_format", "S3 path format", "failed", detail=detail))
        return {
            "ok": False,
            "message": detail,
            "stages": stages,
            "remediation": _remediation(
                "Invalid S3 path",
                ["Use a valid S3 URI like s3://my-bucket/my-prefix/."],
                failed_stage="s3_format",
            ),
            "s3_root": normalized,
        }

    stages.append(_stage("s3_format", "S3 path format", "passed", detail=normalized))

    host = credentials.get("server_hostname") or credentials.get("host")
    http_path = credentials.get("http_path")
    token = credentials.get("access_token") or credentials.get("token")
    client = DatabricksSqlClient(
        server_hostname=str(host or ""),
        http_path=str(http_path or ""),
        access_token=str(token or ""),
    )

    try:
        client.ping()
    except Exception as exc:
        detail = str(exc)[:500]
        stages.append(_stage("credentials", "SQL warehouse connection", "failed", detail=detail))
        return {
            "ok": False,
            "message": f"SQL warehouse connection failed: {detail}",
            "stages": stages,
            "remediation": _remediation(
                "Cannot reach SQL warehouse",
                [
                    "Verify workspace host, SQL warehouse HTTP path, and access token.",
                    "Ensure the warehouse is running and the token is not expired.",
                ],
                failed_stage="credentials",
            ),
            "s3_root": normalized,
        }

    stages.append(_stage("credentials", "SQL warehouse connection", "passed"))

    try:
        ext_rows = client.fetch_all("SHOW EXTERNAL LOCATIONS")
    except Exception as exc:
        detail = str(exc)[:500]
        stages.append(_stage("external_location", "External location registry", "failed", detail=detail))
        remediation = classify_storage_error(detail)
        return {
            "ok": False,
            "message": f"Could not list external locations: {detail}",
            "stages": stages,
            "remediation": remediation,
            "s3_root": normalized,
        }

    match = _find_external_location(ext_rows, normalized)
    if not match:
        stages.append(
            _stage(
                "external_location",
                "External location covers S3 path",
                "failed",
                detail=f"No location found for {normalized}",
            )
        )
        return {
            "ok": False,
            "message": f"No Unity Catalog external location covers {normalized}.",
            "stages": stages,
            "remediation": classify_storage_error("EXTERNAL_LOCATION_DOES_NOT_EXIST"),
            "s3_root": normalized,
        }

    loc_name = str(match.get("name") or match.get("Name") or "")
    loc_url = str(match.get("url") or match.get("URL") or "")
    stages.append(
        _stage(
            "external_location",
            "External location covers S3 path",
            "passed",
            detail=f"{loc_name} → {loc_url}" if loc_name else loc_url,
        )
    )

    if not run_probe:
        return {"ok": True, "message": "Storage prerequisites verified.", "stages": stages, "s3_root": normalized}

    probe_catalog = quote_identifier(
        f"dq_storage_probe_{connection_id.replace('-', '')[:12]}"
    )
    probe_path = normalized.rstrip("/") + "/_probe/"
    escaped_path = probe_path.replace("'", "''")
    create_sql = (
        f"CREATE CATALOG IF NOT EXISTS {probe_catalog} "
        f"MANAGED LOCATION '{escaped_path}'"
    )
    drop_sql = f"DROP CATALOG IF EXISTS {probe_catalog} CASCADE"

    try:
        client.execute(create_sql)
        storage_root = read_catalog_storage_root(
            client,
            f"dq_storage_probe_{connection_id.replace('-', '')[:12]}",
        )
        client.execute(drop_sql)
        if storage_root and not storage_root.lower().startswith("s3://"):
            stages.append(
                _stage(
                    "storage_probe",
                    "Storage access probe",
                    "warning",
                    detail=f"Probe catalog created; storage root: {storage_root}",
                )
            )
        else:
            stages.append(
                _stage(
                    "storage_probe",
                    "Storage access probe",
                    "passed",
                    detail=storage_root or probe_path,
                )
            )
    except Exception as exc:
        detail = str(exc)[:800]
        try:
            client.execute(drop_sql)
        except Exception:
            pass
        stages.append(_stage("storage_probe", "Storage access probe", "failed", detail=detail))
        remediation = classify_storage_error(detail)
        return {
            "ok": False,
            "message": f"Storage access probe failed: {detail}",
            "stages": stages,
            "remediation": remediation,
            "s3_root": normalized,
        }

    return {
        "ok": True,
        "message": "Custom S3 storage verified.",
        "stages": stages,
        "s3_root": normalized,
        "external_location": loc_name or loc_url,
    }


def resolve_s3_root_for_connection(connection_doc: dict[str, Any]) -> str | None:
    """
    Managed location for this connection's DQ catalog.

    Returns a normalized S3 URI only when the user configured ``s3_root`` on the
    connection (Integrations UI). When unset or blank, returns ``None`` so
    provisioning uses Databricks workspace default managed storage.

    Does not read ``DATABRICKS_DQ_S3_ROOT`` — that env var is for bootstrap scripts only.
    """
    raw = connection_doc.get("s3_root")
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return normalize_s3_root(text)
    except ValueError:
        return text


def probe_catalog_name_for_connection(connection_id: str) -> str:
    return catalog_name_for_connection(connection_id).replace("`", "")
