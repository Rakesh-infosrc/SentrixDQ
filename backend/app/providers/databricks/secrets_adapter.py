"""Databricks Secret Scope backed secrets provider."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.control_plane_store import (
    CREDENTIALS_BOOTSTRAP_PATH,
    bootstrap_delete_credentials,
    bootstrap_load_credentials,
    bootstrap_save_credentials,
)
from app.services.integrations.base import _read_encrypted_file, _write_encrypted_file

logger = logging.getLogger(__name__)

SECRET_KEYS = ("password", "secret", "secret_access_key", "token", "api_key", "private_key", "access_token")


class DatabricksSecretsAdapter:
    def _local_key(self, connector: str, connection_id: str | None) -> str:
        return f"{connector}:{connection_id}" if connection_id else connector

    def save_secret(
        self,
        connector: str,
        payload: dict[str, Any],
        connection_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist credentials locally when permitted; otherwise Secret Scope + Delta only."""
        from app.services.platform.native_mode import local_secrets_allowed

        now = datetime.now(timezone.utc).isoformat()
        local_key = self._local_key(connector, connection_id)
        if local_secrets_allowed():
            bootstrap_save_credentials(connector, str(connection_id or ""), payload)

        if connector == "databricks" and connection_id:
            from app.providers.databricks.connection_runtime import clear_runtime_cache

            clear_runtime_cache()

        if local_secrets_allowed():
            return {"name": local_key, "version": "local-encrypted", "last_changed": now}
        return {"name": local_key, "version": "secret-scope", "last_changed": now}

    def load_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        if connector == "databricks" and connection_id:
            from app.services.databricks.workspace_identity import (
                WORKSPACE_CONNECTION_ID,
                is_workspace_identity_active,
                resolve_sql_credentials,
            )
            from app.services.integrations.databricks import normalize_databricks_payload

            if is_workspace_identity_active() and connection_id == WORKSPACE_CONNECTION_ID:
                return normalize_databricks_payload(resolve_sql_credentials())
            raw = bootstrap_load_credentials(connector, str(connection_id))
            if raw:
                from app.services.integrations.databricks import normalize_databricks_payload

                return normalize_databricks_payload(dict(raw))
            try:
                from app.providers.databricks.connection_registry import resolve_connection_credentials

                return resolve_connection_credentials(connection_id, connector)
            except Exception as exc:
                logger.debug(
                    "[databricks-secrets] registry load failed id=%s: %s",
                    connection_id,
                    exc,
                )
                return None
        return bootstrap_load_credentials(connector, str(connection_id or ""))

    def delete_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> bool:
        if connector == "databricks" and connection_id:
            bootstrap_delete_credentials(connector, connection_id)
            from app.providers.databricks.connection_runtime import clear_runtime_cache

            clear_runtime_cache()
            return True
        local_key = self._local_key(connector, connection_id)
        data = _read_encrypted_file(CREDENTIALS_BOOTSTRAP_PATH)
        if local_key not in data:
            return False
        data.pop(local_key, None)
        _write_encrypted_file(CREDENTIALS_BOOTSTRAP_PATH, data)
        return True

    def masked_secret(self, connector: str) -> dict[str, Any] | None:
        payload = self.load_secret(connector)
        if not payload:
            return None
        masked = dict(payload)
        for key in list(masked):
            if any(secret_key in key.lower() for secret_key in SECRET_KEYS):
                masked[key] = "***"
        return masked
