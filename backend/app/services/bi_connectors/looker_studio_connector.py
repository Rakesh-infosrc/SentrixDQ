"""
Looker Studio (Data Studio) connector — REPORT/DATA_SOURCE asset discovery.

Widget SQL is not available from Google APIs. Use ``looker_studio`` package for
datasource metadata, logical KPIs, and BigQuery warehouse lineage.
"""

from __future__ import annotations

import logging
from typing import Any

from app.services.bi_connectors.looker_studio.asset_client import LookerStudioAssetClient
from app.services.bi_connectors.looker_studio.kpi_analyzer import widgets_from_metadata
from app.services.bi_connectors.looker_studio.metadata_extractor import LookerStudioMetadataExtractor

logger = logging.getLogger(__name__)


class LookerStudioConnector:
    """OAuth refresh-token client for Looker Studio asset discovery."""

    def __init__(
        self,
        *,
        oauth_client_id: str,
        oauth_client_secret: str,
        refresh_token: str,
        bi_creds: dict[str, Any] | None = None,
    ):
        self.oauth_client_id = oauth_client_id.strip()
        self.oauth_client_secret = oauth_client_secret.strip()
        self.refresh_token = refresh_token.strip()
        self._bi_creds = bi_creds or {
            "looker_studio_oauth_client_id": oauth_client_id,
            "looker_studio_oauth_client_secret": oauth_client_secret,
            "looker_studio_refresh_token": refresh_token,
        }
        self._client = LookerStudioAssetClient(
            oauth_client_id=oauth_client_id,
            oauth_client_secret=oauth_client_secret,
            refresh_token=refresh_token,
        )

    async def fetch_dashboards(self) -> tuple[list[dict[str, str]], str | None]:
        """LS-1: List reports (REPORT assets)."""
        return await self._client.list_reports()

    async def fetch_data_sources(self) -> tuple[list[dict[str, Any]], str | None]:
        """LS-2: List data sources (DATA_SOURCE assets)."""
        return await self._client.list_data_sources()

    async def extract_full_metadata(self, report_id: str) -> dict[str, Any]:
        """
        Datasource-based metadata for KPI flows (no widget SQL placeholders).
        """
        extractor = LookerStudioMetadataExtractor(self._client, bi_creds=self._bi_creds)
        meta = await extractor.extract_dashboard_metadata(report_id)
        kpi_widgets = widgets_from_metadata(meta)
        legacy_widgets = [
            {
                "widget_id": w.get("widget_id"),
                "title": w.get("title"),
                "type": w.get("type"),
                "datasets": w.get("dataset_ids") or [],
                "sql_queries": [],
                "data_recipe": w.get("data_recipe"),
            }
            for w in kpi_widgets
        ]
        return {
            "title": meta.report.report_name,
            "widgets": legacy_widgets,
            "looker_studio_metadata": meta.to_dict(),
        }
