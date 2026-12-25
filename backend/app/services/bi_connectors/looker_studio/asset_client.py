"""Looker Studio Data Studio API client (assets:search only — no widget SQL APIs)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.services.bi_connectors.looker_studio.parsers import asset_to_datasource, asset_to_report

logger = logging.getLogger(__name__)

LOOKER_STUDIO_SCOPE = "https://www.googleapis.com/auth/datastudio.readonly"
ASSETS_SEARCH_URL = "https://datastudio.googleapis.com/v1/assets:search"


class LookerStudioAssetClient:
    """OAuth client for REPORT and DATA_SOURCE asset discovery."""

    def __init__(
        self,
        *,
        oauth_client_id: str,
        oauth_client_secret: str,
        refresh_token: str,
    ):
        self.oauth_client_id = oauth_client_id.strip()
        self.oauth_client_secret = oauth_client_secret.strip()
        self.refresh_token = refresh_token.strip()
        self._access_token: str | None = None

    def _refresh_access_token(self) -> str:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        creds = Credentials(
            None,
            refresh_token=self.refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=self.oauth_client_id,
            client_secret=self.oauth_client_secret,
            scopes=[LOOKER_STUDIO_SCOPE],
        )
        creds.refresh(Request())
        self._access_token = creds.token
        return self._access_token or ""

    async def search_assets(
        self,
        asset_type: str,
        *,
        page_size: int = 100,
        query: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """
        Search assets via ``assets:search``.

        ``asset_type``: ``REPORT`` or ``DATA_SOURCE``.
        """
        if not self.refresh_token or not self.oauth_client_id or not self.oauth_client_secret:
            return [], "Missing OAuth client id, secret, or refresh token."

        try:
            token = self._refresh_access_token()
        except Exception as e:
            logger.error("Looker Studio token refresh failed: %s", e)
            return [], f"Token refresh failed: {e}"

        headers = {"Authorization": f"Bearer {token}"}
        params: dict[str, str] = {"assetTypes": asset_type, "pageSize": str(page_size)}
        if query:
            params["query"] = query

        out: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient() as client:
                page_token: str | None = None
                while True:
                    req_params = dict(params)
                    if page_token:
                        req_params["pageToken"] = page_token
                    res = await client.get(
                        ASSETS_SEARCH_URL,
                        headers=headers,
                        params=req_params,
                        timeout=45,
                    )
                    if res.status_code != 200:
                        msg = res.text[:500] if res.text else res.reason_phrase
                        logger.error(
                            "Looker Studio assets:search failed (%s) type=%s: %s",
                            res.status_code,
                            asset_type,
                            msg,
                        )
                        return [], (
                            f"Looker Studio API returned {res.status_code} for {asset_type}. "
                            f"Detail: {msg}"
                        )
                    data = res.json()
                    for asset in data.get("assets") or []:
                        if asset.get("trashed"):
                            continue
                        out.append(asset)
                    page_token = data.get("nextPageToken")
                    if not page_token:
                        break
        except Exception as e:
            logger.error("Looker Studio search_assets error type=%s: %s", asset_type, e)
            return [], str(e)
        return out, None

    async def list_reports(self) -> tuple[list[dict[str, str]], str | None]:
        """LS-1: REPORT discovery for dashboard list UI."""
        assets, err = await self.search_assets("REPORT")
        if err:
            return [], err
        boards: list[dict[str, str]] = []
        for asset in assets:
            parsed = asset_to_report(asset)
            rid = parsed["report_id"]
            if not rid:
                continue
            title = parsed["report_name"]
            boards.append(
                {
                    "title": title,
                    "id": rid,
                    "label": title,
                    "value": rid,
                }
            )
        return boards, None

    async def list_data_sources(self) -> tuple[list[dict[str, Any]], str | None]:
        """LS-2: DATA_SOURCE discovery."""
        assets, err = await self.search_assets("DATA_SOURCE")
        if err:
            return [], err
        return [asset_to_datasource(a) for a in assets], None
