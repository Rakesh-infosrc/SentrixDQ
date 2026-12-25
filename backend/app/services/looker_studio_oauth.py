"""
Looker Studio OAuth 2.0 (authorization code) for GCP connection BI setup.

Customers register a Google OAuth web client and add the callback URL in Cloud Console.
Refresh tokens are stored on the bigquery connection secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Any
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

LOOKER_STUDIO_SCOPES = (
    "https://www.googleapis.com/auth/datastudio.readonly "
    "https://www.googleapis.com/auth/userinfo.email"
)
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
STATE_TTL_SEC = 600


def _signing_key() -> bytes:
    from app.core.config import get_settings

    settings = get_settings()
    raw = (settings.credentials_encryption_key or "").strip()
    if not raw:
        raw = "data-sentinel-dev-looker-studio-oauth"
        logger.warning(
            "CREDENTIALS_ENCRYPTION_KEY unset; using dev-only OAuth state signing key"
        )
    return raw.encode("utf-8")


def build_oauth_state(
    *,
    connection_id: str,
    user_id: str,
    datasource: str = "bi_looker_studio",
) -> str:
    payload = {
        "cid": connection_id,
        "uid": user_id,
        "ds": datasource,
        "exp": int(time.time()) + STATE_TTL_SEC,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_signing_key(), raw.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def parse_oauth_state(state: str) -> dict[str, Any]:
    if not state or "." not in state:
        raise ValueError("Invalid OAuth state")
    raw, sig = state.rsplit(".", 1)
    expected = hmac.new(_signing_key(), raw.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise ValueError("OAuth state signature mismatch")
    padded = raw + "=" * (-len(raw) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded.encode("utf-8")))
    if int(payload.get("exp") or 0) < int(time.time()):
        raise ValueError("OAuth state expired")
    if not payload.get("cid"):
        raise ValueError("OAuth state missing connection id")
    return payload


def oauth_redirect_uri(*, request_base_url: str | None = None) -> str:
    from app.core.config import get_settings

    settings = get_settings()
    if settings.looker_studio_oauth_redirect_uri:
        return settings.looker_studio_oauth_redirect_uri.strip().rstrip("/")
    if request_base_url:
        base = request_base_url.rstrip("/")
        return f"{base}/api/integrations/bigquery/looker-studio/oauth/callback"
    return f"http://127.0.0.1:{settings.port}/api/integrations/bigquery/looker-studio/oauth/callback"


def frontend_integrations_return_url(
    *,
    connection_id: str,
    status: str,
    message: str | None = None,
    datasource: str = "bi_looker_studio",
) -> str:
    from app.core.config import get_settings
    from urllib.parse import quote

    settings = get_settings()
    base = (settings.frontend_base_url or "http://localhost:8080").rstrip("/")
    params = urlencode(
        {
            "section": "bi",
            "bi_tool": datasource,
            "connection_id": connection_id,
            "looker_studio_oauth": status,
            **({"looker_studio_message": message} if message else {}),
        }
    )
    return f"{base}/integrations?{params}"


def build_authorization_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
) -> str:
    q = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": LOOKER_STUDIO_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
    )
    return f"{GOOGLE_AUTH_URL}?{q}"


async def exchange_code_for_tokens(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict[str, Any]:
    async with httpx.AsyncClient() as client:
        res = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=30,
        )
    if res.status_code != 200:
        logger.error("Looker Studio token exchange failed: %s", res.text[:500])
        raise ValueError(f"Token exchange failed: {res.text[:200]}")
    data = res.json()
    if not data.get("refresh_token"):
        raise ValueError(
            "Google did not return a refresh token. Revoke prior access and reconnect "
            "with prompt=consent, or use a new OAuth client."
        )
    return data


def studio_oauth_status(creds: dict[str, Any] | None) -> dict[str, bool]:
    if not creds:
        return {"configured": False, "connected": False}
    has_client = bool((creds.get("looker_studio_oauth_client_id") or "").strip())
    has_refresh = bool((creds.get("looker_studio_refresh_token") or "").strip())
    return {
        "configured": has_client,
        "connected": has_refresh,
    }
