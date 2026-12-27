"""Databricks App workspace identity — service principal and on-behalf-of user tokens."""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any

import requests

from app.core.config import get_settings
from app.core.databricks_config import get_databricks_settings
from app.core.request_context import get_request_headers, get_user_access_token

logger = logging.getLogger(__name__)

WORKSPACE_CONNECTION_ID = "workspace-native"

_SP_TOKEN_CACHE: dict[str, Any] = {"token": None, "expires_at": 0.0}

_USER_HEADER_CANDIDATES = (
    "x-forwarded-access-token",
    "x-databricks-user-access-token",
)
_EMAIL_HEADER_CANDIDATES = (
    "x-forwarded-email",
    "x-databricks-user-email",
    "x-databricks-user",
)
_USERNAME_HEADER_CANDIDATES = (
    "x-forwarded-preferred-username",
    "x-databricks-username",
    "x-forwarded-user",
)


def is_workspace_identity_active() -> bool:
    settings = get_settings()
    if (settings.platform or "").lower() != "databricks":
        return False
    if settings.workspace_identity_enabled is False:
        return False
    if settings.workspace_identity_enabled is True:
        return True
    if settings.workspace_identity_dev_simulate:
        return True
    return bool(os.getenv("DATABRICKS_CLIENT_ID"))


def workspace_host() -> str | None:
    dbx = get_databricks_settings()
    if dbx.host:
        return dbx.host
    return os.getenv("DATABRICKS_HOST")


def warehouse_http_path() -> str | None:
    dbx = get_databricks_settings()
    return (dbx.http_path or os.getenv("DATABRICKS_HTTP_PATH") or "").strip() or None


def _header_value(headers: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    lowered = {str(k).lower(): str(v) for k, v in headers.items() if v is not None}
    for key in candidates:
        val = lowered.get(key)
        if val and val.strip():
            return val.strip()
    return None


def extract_user_access_token(headers: dict[str, str] | None = None) -> str | None:
    headers = headers or get_request_headers()
    token = _header_value(headers, _USER_HEADER_CANDIDATES)
    if token:
        return token
    settings = get_settings()
    if settings.workspace_identity_dev_simulate:
        return os.getenv("WORKSPACE_DEV_ACCESS_TOKEN")
    return None


def extract_user_email(headers: dict[str, str] | None = None) -> str | None:
    headers = headers or get_request_headers()
    return _header_value(headers, _EMAIL_HEADER_CANDIDATES)


def extract_username_hint(headers: dict[str, str] | None = None) -> str | None:
    headers = headers or get_request_headers()
    return _header_value(headers, _USERNAME_HEADER_CANDIDATES)


def get_service_principal_token(*, force_refresh: bool = False) -> str | None:
    """OAuth client-credentials token for the App service principal."""
    now = time.time()
    if not force_refresh and _SP_TOKEN_CACHE.get("token") and float(_SP_TOKEN_CACHE.get("expires_at") or 0) > now + 30:
        return str(_SP_TOKEN_CACHE["token"])

    dbx = get_databricks_settings()
    client_id = dbx.client_id or os.getenv("DATABRICKS_CLIENT_ID")
    client_secret = dbx.client_secret or os.getenv("DATABRICKS_CLIENT_SECRET")
    host = workspace_host()
    if not client_id or not client_secret or not host:
        return None

    hostname = host.removeprefix("https://").removeprefix("http://").strip("/")
    try:
        response = requests.post(
            f"https://{hostname}/oidc/v1/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": "all-apis",
            },
            timeout=dbx.request_timeout_seconds,
        )
        if response.status_code >= 400:
            logger.warning("[workspace-identity] SP token request failed: %s", response.text[:200])
            return None
        payload = response.json()
        token = str(payload.get("access_token") or "")
        if not token:
            return None
        expires_in = int(payload.get("expires_in") or 3600)
        _SP_TOKEN_CACHE["token"] = token
        _SP_TOKEN_CACHE["expires_at"] = now + max(60, expires_in - 60)
        return token
    except Exception as exc:
        logger.warning("[workspace-identity] SP token error: %s", exc)
        return None


def fetch_current_user_profile(*, access_token: str | None = None) -> dict[str, Any] | None:
    token = access_token or get_user_access_token() or extract_user_access_token()
    host = workspace_host()
    if not token or not host:
        return None
    hostname = host.removeprefix("https://").removeprefix("http://").strip("/")
    settings = get_databricks_settings()
    try:
        response = requests.get(
            f"https://{hostname}/api/2.0/preview/scim/v2/Me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=settings.request_timeout_seconds,
        )
        if response.status_code >= 400:
            logger.debug("[workspace-identity] current user lookup failed: %s", response.status_code)
            return None
        return response.json()
    except Exception as exc:
        logger.debug("[workspace-identity] current user lookup error: %s", exc)
        return None


def resolve_workspace_user_identity(headers: dict[str, str] | None = None) -> dict[str, str]:
    """Return username + email for the current workspace user."""
    headers = headers or get_request_headers()
    profile = fetch_current_user_profile(access_token=extract_user_access_token(headers))
    if profile:
        emails = profile.get("emails") or []
        primary_email = ""
        if isinstance(emails, list) and emails:
            primary = emails[0]
            if isinstance(primary, dict):
                primary_email = str(primary.get("value") or "")
            else:
                primary_email = str(primary)
        username = str(profile.get("userName") or profile.get("displayName") or primary_email or "").strip()
        display = str(profile.get("displayName") or username).strip()
        if username:
            return {
                "username": username,
                "email": primary_email or extract_user_email(headers) or f"{username}@workspace.local",
                "name": display or username,
            }

    email = extract_user_email(headers)
    username = extract_username_hint(headers) or (email.split("@")[0] if email else "")
    if username:
        return {
            "username": username,
            "email": email or f"{username}@workspace.local",
            "name": username,
        }

    if get_settings().workspace_identity_dev_simulate:
        dev_user = os.getenv("WORKSPACE_DEV_USERNAME", "workspace-dev-user")
        return {
            "username": dev_user,
            "email": os.getenv("WORKSPACE_DEV_EMAIL", f"{dev_user}@workspace.local"),
            "name": dev_user,
        }
    return {}


def _token_supports_sql(token: str) -> bool:
    """Return False when a JWT OBO token explicitly lists OAuth scopes without ``sql``."""
    parts = token.split(".")
    if len(parts) != 3:
        return True
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        raw_scopes = claims.get("scope") if claims.get("scope") is not None else claims.get("scp")
        if raw_scopes is None:
            return True
        if isinstance(raw_scopes, str):
            scopes = {s.strip() for s in raw_scopes.split() if s.strip()}
        elif isinstance(raw_scopes, list):
            scopes = {str(s).strip() for s in raw_scopes if str(s).strip()}
        else:
            return True
        if not scopes:
            return True
        return "sql" in scopes or "all-apis" in scopes
    except Exception:
        return True


def resolve_sql_credentials(*, prefer_user: bool = True) -> dict[str, Any]:
    """
    Resolve SQL warehouse credentials for the active workspace context.

    Prefers the forwarded user token (OBO) when it includes ``sql`` scope;
    falls back to the App Service Principal token otherwise.
    """
    host = workspace_host()
    http_path = warehouse_http_path()
    if not host or not http_path:
        raise RuntimeError(
            "Databricks workspace SQL configuration is incomplete. "
            "Set DATABRICKS_HOST and DATABRICKS_HTTP_PATH (or bind sql-warehouse in app.yaml)."
        )

    token: str | None = None
    used_user_token = False
    if prefer_user:
        user_token = get_user_access_token() or extract_user_access_token()
        if user_token and _token_supports_sql(user_token):
            token = user_token
            used_user_token = True
    if not token:
        token = get_service_principal_token()
    if not token:
        raise RuntimeError(
            "No Databricks access token available. Enable user authorization on the App "
            "or ensure DATABRICKS_CLIENT_ID/SECRET are injected."
        )

    hostname = host.removeprefix("https://").removeprefix("http://").strip("/")
    return {
        "server_hostname": hostname,
        "http_path": http_path,
        "access_token": token,
        "auth_mode": "user" if used_user_token else "service_principal",
    }


def list_unity_catalogs(*, access_token: str | None = None) -> list[str]:
    token = access_token
    if not token:
        token = get_user_access_token() or extract_user_access_token() or get_service_principal_token()
    host = workspace_host()
    if not token or not host:
        return []
    hostname = host.removeprefix("https://").removeprefix("http://").strip("/")
    settings = get_databricks_settings()
    catalogs: list[str] = []
    rest_ok = False
    try:
        params: dict[str, Any] = {}
        while True:
            response = requests.get(
                f"https://{hostname}/api/2.0/unity-catalog/catalogs",
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                timeout=settings.request_timeout_seconds,
            )
            if response.status_code >= 400:
                rest_ok = False
                break
            rest_ok = True
            payload = response.json()
            for item in (payload.get("catalogs") or []):
                if isinstance(item, dict) and item.get("name"):
                    catalogs.append(str(item["name"]))
            next_token = payload.get("next_page_token")
            if not next_token:
                break
            params = {"page_token": next_token}
        if rest_ok:
            return [c for c in catalogs if c and not c.startswith("system")]
    except Exception:
        rest_ok = False

    if access_token is None:
        try:
            from databricks import sql  # type: ignore

            creds = resolve_sql_credentials()
            with sql.connect(
                server_hostname=creds["server_hostname"],
                http_path=creds["http_path"],
                access_token=creds["access_token"],
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute("SHOW CATALOGS")
                    rows = cur.fetchall()
                    cols = [c[0] for c in (cur.description or [])]
            idx = cols.index("catalog") if "catalog" in cols else 0
            return [
                str(r[idx])
                for r in rows
                if r and r[idx] and not str(r[idx]).startswith("system")
            ]
        except Exception as exc:
            logger.debug("[workspace-identity] SQL SHOW CATALOGS fallback skipped: %s", exc)
    return []


def default_control_catalog() -> str | None:
    dbx = get_databricks_settings()
    configured = (dbx.default_catalog or "").strip()
    if configured:
        return configured
    catalogs = list_unity_catalogs()
    return catalogs[0] if catalogs else None
