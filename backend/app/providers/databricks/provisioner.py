"""Provision Unity Catalog objects for the Databricks-native backend."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.core.databricks_config import get_databricks_settings
from app.providers.databricks.ddl import (
    PRODUCT_SCHEMAS,
    PRODUCT_VOLUMES,
    create_catalog_statement,
    create_schema_statement,
    create_volume_statement,
    product_table_specs,
)
from app.providers.databricks.sql_client import DatabricksSqlClient

logger = logging.getLogger(__name__)


def _sanitize_uc_catalog_name(raw: str) -> str:
    normalized = "".join(ch if ch.isalnum() else "_" for ch in raw.strip().lower())
    normalized = "_".join(part for part in normalized.split("_") if part)
    if not normalized:
        normalized = "dq_data"
    if normalized[0].isdigit():
        normalized = f"dq_{normalized}"
    return normalized


def catalog_name_for_connection(connection_id: str, *, stem: str | None = None) -> str:
    """
    Unique Unity Catalog name for a saved connection.

    Pattern: ``{stem}_{connection_id_suffix}`` (default ``dq_data_a1b2c3d4e5f6``).
    Does not embed the user-facing connection display name.
    """
    settings = get_databricks_settings()
    base_stem = stem or settings.catalog_stem
    suffix = connection_id.replace("-", "").lower()[:12]
    return _sanitize_uc_catalog_name(f"{base_stem}_{suffix}")


def normalize_catalog_name(connection_name: str, *, prefix: str | None = None) -> str:
    """Legacy helper — prefer ``catalog_name_for_connection(connection_id)``."""
    settings = get_databricks_settings()
    base_prefix = prefix or settings.catalog_prefix
    raw = f"{base_prefix}_{connection_name}".strip().lower()
    return _sanitize_uc_catalog_name(raw)


@dataclass(frozen=True)
class ProvisioningResult:
    catalog: str
    schemas_created: int
    tables_created: int
    volumes_created: int
    managed_location: str | None = None


class DatabricksProvisioner:
    def __init__(self, client: DatabricksSqlClient | None = None) -> None:
        self.client = client or DatabricksSqlClient()

    def validate_workspace_access(self) -> bool:
        return self.client.ping()

    def provision_catalog(
        self,
        catalog: str,
        *,
        managed_location: str | None = None,
    ) -> ProvisioningResult:
        specs = product_table_specs()
        statements: list[str] = [create_catalog_statement(catalog, managed_location)]
        statements.extend(create_schema_statement(catalog, schema) for schema in PRODUCT_SCHEMAS)
        statements.extend(spec.create_statement(catalog) for spec in specs)
        statements.extend(
            create_volume_statement(catalog, "artifacts", volume)
            for volume in PRODUCT_VOLUMES
        )
        # Single warehouse session — avoids 20+ connect/disconnect cycles (major latency win).
        self.client.execute_many(statements)
        from app.providers.databricks.control_plane_store import mark_control_config_schema_ensured
        from app.providers.databricks.ddl import mark_catalog_ddl_ensured

        mark_control_config_schema_ensured(catalog)
        mark_catalog_ddl_ensured(catalog)
        logger.info(
            "[databricks-provisioner] provisioned catalog=%s managed_location=%s tables=%d",
            catalog,
            managed_location,
            len(specs),
        )
        return ProvisioningResult(
            catalog=catalog,
            schemas_created=len(PRODUCT_SCHEMAS),
            tables_created=len(specs),
            volumes_created=len(PRODUCT_VOLUMES),
            managed_location=managed_location,
        )

    def provision_for_connection(
        self,
        connection_id: str,
        *,
        catalog_name: str | None = None,
        s3_root: str | None = None,
    ) -> ProvisioningResult:
        catalog = catalog_name or catalog_name_for_connection(connection_id)
        return self.provision_catalog(catalog, managed_location=s3_root)

    def provision_default_catalog(self) -> ProvisioningResult:
        settings = get_databricks_settings()
        catalog = settings.default_catalog or normalize_catalog_name("default")
        return self.provision_catalog(catalog, managed_location=settings.default_s3_root)


def provision_catalog_with_connection_credentials(
    *,
    connection_id: str,
    credentials: dict[str, object],
    s3_root: str | None = None,
    catalog_name: str | None = None,
) -> ProvisioningResult:
    """Provision inside the Databricks workspace represented by a saved connection."""

    host = credentials.get("server_hostname") or credentials.get("host")
    http_path = credentials.get("http_path")
    token = credentials.get("access_token") or credentials.get("token")
    client = DatabricksSqlClient(
        server_hostname=str(host or ""),
        http_path=str(http_path or ""),
        access_token=str(token or ""),
    )
    return DatabricksProvisioner(client=client).provision_for_connection(
        connection_id,
        catalog_name=catalog_name,
        s3_root=s3_root,
    )
