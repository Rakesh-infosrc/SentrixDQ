"""Azure AD + Power BI REST API client (service principal)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

POWERBI_SCOPE = "https://analysis.windows.net/powerbi/api/.default"
POWERBI_API = "https://api.powerbi.com/v1.0/myorg"


class PowerBiClient:
    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        workspace_id: str | None = None,
    ):
        self.tenant_id = tenant_id.strip()
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.workspace_id = (workspace_id or "").strip() or None
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def _api_base(self) -> str:
        if self.workspace_id:
            return f"{POWERBI_API}/groups/{self.workspace_id}"
        return POWERBI_API

    async def _ensure_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token

        url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": POWERBI_SCOPE,
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(url, data=data, timeout=30)
            if res.status_code != 200:
                msg = res.text[:500] if res.text else res.reason_phrase
                raise RuntimeError(f"Power BI auth failed ({res.status_code}): {msg}")
            body = res.json()
        self._token = str(body.get("access_token") or "")
        expires_in = int(body.get("expires_in") or 3600)
        self._token_expires_at = time.time() + expires_in
        if not self._token:
            raise RuntimeError("Power BI auth returned no access token")
        return self._token

    async def get_json(self, path: str, *, params: dict[str, str] | None = None) -> dict[str, Any]:
        token = await self._ensure_token()
        url = f"{self._api_base()}/{path.lstrip('/')}"
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient() as client:
            res = await client.get(url, headers=headers, params=params, timeout=45)
            if res.status_code != 200:
                msg = res.text[:500] if res.text else res.reason_phrase
                raise RuntimeError(f"Power BI API {path} failed ({res.status_code}): {msg}")
            return res.json()
