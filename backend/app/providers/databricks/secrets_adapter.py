"""Databricks Secret Scope + Delta control-plane secrets provider."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

import requests
from cryptography.fernet import Fernet, InvalidToken

from app.providers.databricks.control_plane_store import (
    CREDENTIALS_BOOTSTRAP_PATH,
    bootstrap_delete_credentials,
    bootstrap_load_credentials,
    bootstrap_save_credentials,
    ensure_control_config_schema,
    platform_catalog,
    platform_sql_client,
)
from app.providers.databricks.sql_client import quote_fqn, quote_identifier
from app.services.integrations.base import _read_encrypted_file, _write_encrypted_file

logger = logging.getLogger(__name__)

SECRET_KEYS = ("password", "secret", "secret_access_key", "token", "api_key", "private_key", "access_token")

_VAULT_SECRET_SCOPE = "sentrixdq-app-secrets"
_VAULT_SECRET_KEY = "credential-vault-key"
_VAULT_FERNET_CACHE: dict[str, Fernet] = {}
_RUNTIME_SECRETS: dict[str, dict[str, Any]] = {}


def _fernet_from_raw_secret(raw: str) -> Fernet:
    candidate = raw.strip().encode("utf-8")
    try:
        return Fernet(candidate)
    except Exception:
        derived = base64.urlsafe_b64encode(hashlib.sha256(candidate).digest())
        return Fernet(derived)


def _fetch_databricks_vault_secret() -> str | None:
    try:
        from app.core.databricks_config import get_databricks_settings
        from app.services.databricks.workspace_identity import get_service_principal_token, workspace_host

        host = workspace_host()
        token = get_service_principal_token()
        if not host or not token:
            return None
        hostname = host.removeprefix("https://").removeprefix("http://").strip("/")
        resp = requests.get(
            f"https://{hostname}/api/2.0/secrets/get",
            headers={"Authorization": f"Bearer {token}"},
            params={"scope": _VAULT_SECRET_SCOPE, "key": _VAULT_SECRET_KEY},
            timeout=get_databricks_settings().request_timeout_seconds,
        )
        if resp.status_code != 200:
            return None
        encoded = resp.json().get("value")
        if not encoded:
            return None
        return base64.b64decode(str(encoded)).decode("utf-8")
    except Exception as exc:
        logger.debug("[databricks-secrets] vault key fetch skipped: %s", exc)
        return None


def _vault_fernet() -> Fernet | None:
    if "fernet" in _VAULT_FERNET_CACHE:
        return _VAULT_FERNET_CACHE["fernet"]

    from app.core.config import get_settings
    from app.core.databricks_config import get_databricks_settings

    raw = (get_settings().credentials_encryption_key or "").strip()
    if not raw:
        raw = (_fetch_databricks_vault_secret() or "").strip()
    if not raw:
        dbx = get_databricks_settings()
        seed = "|".join(
            part
            for part in (
                dbx.client_id or os.getenv("DATABRICKS_CLIENT_ID") or "",
                dbx.client_secret or os.getenv("DATABRICKS_CLIENT_SECRET") or "",
                dbx.host or os.getenv("DATABRICKS_HOST") or "",
            )
            if part
        )
        raw = seed
    if not raw:
        return None

    fernet = _fernet_from_raw_secret(raw)
    _VAULT_FERNET_CACHE["fernet"] = fernet
    return fernet


def _encrypt_payload(payload: dict[str, Any]) -> str | None:
    fernet = _vault_fernet()
    if not fernet:
        return None
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return fernet.encrypt(raw).decode("ascii")


def _decrypt_payload(token_text: str) -> dict[str, Any] | None:
    fernet = _vault_fernet()
    if not fernet or not token_text:
        return None
    try:
        raw = fernet.decrypt(token_text.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (InvalidToken, Exception) as exc:
        logger.debug("[databricks-secrets] decrypt failed: %s", exc)
        return None


def _save_platform_secret(connector: str, connection_id: str, payload: dict[str, Any]) -> bool:
    catalog = platform_catalog()
    client = platform_sql_client()
    if not catalog or not client or not connection_id:
        return False
    encrypted = _encrypt_payload(payload)
    if not encrypted:
        return False

    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "connection_id": connection_id,
        "connector": connector,
        "secret_type": "fernet",
        "version": "1",
        "last_changed": now,
        "encrypted_payload": encrypted,
    }
    fqn = quote_fqn(catalog, "control", "connection_secrets")
    row = {
        "connection_id": connection_id,
        "connector": connector,
        "secret_scope": _VAULT_SECRET_SCOPE,
        "secret_key": f"{connector}:{connection_id}",
        "secret_type": "fernet",
        "version": "1",
        "last_changed": now,
        "document_json": json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
    }
    columns = list(row.keys())
    delete_sql = (
        f"DELETE FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
        f"AND {quote_identifier('connector')} = ?"
    )
    column_sql = ", ".join(quote_identifier(c) for c in columns)
    placeholders = ", ".join("?" for _ in columns)
    insert_sql = f"INSERT INTO {fqn} ({column_sql}) VALUES ({placeholders})"
    try:
        ensure_control_config_schema(catalog, client)
        client.execute(delete_sql, (connection_id, connector))
        client.execute(insert_sql, tuple(row[c] for c in columns))
        return True
    except Exception as exc:
        logger.warning("[databricks-secrets] platform save failed id=%s: %s", connection_id, exc)
        return False


def _load_platform_secret(connector: str, connection_id: str) -> dict[str, Any] | None:
    catalog = platform_catalog()
    client = platform_sql_client()
    if not catalog or not client or not connection_id:
        return None
    fqn = quote_fqn(catalog, "control", "connection_secrets")
    try:
        ensure_control_config_schema(catalog, client)
        row = client.fetch_one(
            f"SELECT {quote_identifier('document_json')} FROM {fqn} "
            f"WHERE {quote_identifier('connection_id')} = ? "
            f"AND {quote_identifier('connector')} = ? LIMIT 1",
            (connection_id, connector),
        )
        if not row or not row.get("document_json"):
            return None
        doc = json.loads(str(row["document_json"]))
        enc = doc.get("encrypted_payload") if isinstance(doc, dict) else None
        if not enc:
            return None
        return _decrypt_payload(str(enc))
    except Exception as exc:
        logger.debug("[databricks-secrets] platform load failed id=%s: %s", connection_id, exc)
        return None


def _delete_platform_secret(connector: str, connection_id: str) -> None:
    catalog = platform_catalog()
    client = platform_sql_client()
    if not catalog or not client or not connection_id:
        return
    fqn = quote_fqn(catalog, "control", "connection_secrets")
    try:
        client.execute(
            f"DELETE FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
            f"AND {quote_identifier('connector')} = ?",
            (connection_id, connector),
        )
    except Exception as exc:
        logger.debug("[databricks-secrets] platform delete failed id=%s: %s", connection_id, exc)


class DatabricksSecretsAdapter:
    def _local_key(self, connector: str, connection_id: str | None) -> str:
        return f"{connector}:{connection_id}" if connection_id else connector

    def save_secret(
        self,
        connector: str,
        payload: dict[str, Any],
        connection_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist credentials locally when permitted, and in platform Delta vault in native mode."""
        from app.services.platform.native_mode import local_secrets_allowed

        now = datetime.now(timezone.utc).isoformat()
        local_key = self._local_key(connector, connection_id)
        _RUNTIME_SECRETS[local_key] = dict(payload)

        if local_secrets_allowed():
            bootstrap_save_credentials(connector, str(connection_id or ""), payload)

        saved_delta = False
        if connection_id:
            saved_delta = _save_platform_secret(connector, connection_id, payload)
            if connector == "databricks":
                from app.providers.databricks.connection_runtime import clear_runtime_cache

                clear_runtime_cache()

        if local_secrets_allowed():
            return {"name": local_key, "version": "local-encrypted", "last_changed": now}
        if saved_delta:
            return {"name": local_key, "version": "delta-vault", "last_changed": now}
        return {"name": local_key, "version": "secret-scope", "last_changed": now}

    def load_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> dict[str, Any] | None:
        local_key = self._local_key(connector, connection_id)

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
            if not raw:
                raw = _RUNTIME_SECRETS.get(local_key)
            if not raw:
                raw = _load_platform_secret(connector, str(connection_id))
                if raw:
                    _RUNTIME_SECRETS[local_key] = dict(raw)
            if raw:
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

        raw = bootstrap_load_credentials(connector, str(connection_id or ""))
        if not raw:
            raw = _RUNTIME_SECRETS.get(local_key)
        if not raw and connection_id:
            raw = _load_platform_secret(connector, str(connection_id))
            if raw:
                _RUNTIME_SECRETS[local_key] = dict(raw)
        return raw

    def delete_secret(
        self,
        connector: str,
        connection_id: str | None = None,
    ) -> bool:
        local_key = self._local_key(connector, connection_id)
        _RUNTIME_SECRETS.pop(local_key, None)

        if connector == "databricks" and connection_id:
            bootstrap_delete_credentials(connector, connection_id)
            _delete_platform_secret(connector, connection_id)
            from app.providers.databricks.connection_runtime import clear_runtime_cache

            clear_runtime_cache()
            return True

        if connection_id:
            _delete_platform_secret(connector, connection_id)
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
