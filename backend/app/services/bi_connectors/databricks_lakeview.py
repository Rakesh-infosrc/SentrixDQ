import json
import logging
from typing import Any, List, Dict
import httpx
from fastapi import HTTPException
from app.core.config import get_settings

logger = logging.getLogger(__name__)

class DatabricksLakeviewConnector:
    """
    Connector for Databricks Lakeview Dashboards.
    Ported from user-provided script and integrated with Data Sentinel standards.
    """

    def __init__(self, host: str, token: str):
        self.host = host.rstrip('/')
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {min(self.token, self.token[:4] + '*' * 10) if '*' in self.token else self.token}" 
        }
        # Fixed header for actual requests
        self._real_headers = {"Authorization": f"Bearer {self.token}"}

    async def fetch_dashboards(self) -> List[Dict[str, str]]:
        """List all Lakeview dashboards with robust Pagination support."""
        all_dashboards = []
        next_page_token = None
        # Increase page_size to 100 to try and grab all 42 in one shot
        base_url = f"{self.host}/api/2.0/lakeview/dashboards?page_size=100"
        
        try:
            async with httpx.AsyncClient() as client:
                while True:
                    url = base_url
                    if next_page_token:
                        url = f"{base_url}&page_token={next_page_token}"
                    
                    res = await client.get(url, headers=self._real_headers, timeout=45)
                    if res.status_code != 200:
                        logger.error(f"Failed to fetch Databricks dashboards: {res.text}")
                        break
                    
                    data = res.json()
                    chunk = [
                        {
                            "title": d.get("display_name"),
                            "id": d.get("dashboard_id"),
                            "label": d.get("display_name"),
                            "value": d.get("dashboard_id")
                        }
                        for d in data.get("dashboards", [])
                    ]
                    all_dashboards.extend(chunk)
                    
                    # Try multiple possible token keys for robustness
                    next_page_token = data.get("next_page_token") or data.get("next_token")
                    if not next_page_token:
                        break
                        
                return all_dashboards
        except Exception as e:
            logger.error(f"Error fetching Databricks dashboards: {e}")
            return all_dashboards

    async def fetch_dashboard_json(self, dashboard_id: str) -> Dict[str, Any]:
        """Fetch and parse the serialized dashboard JSON (Asynchronous)."""
        url = f"{self.host}/api/2.0/lakeview/dashboards/{dashboard_id}"
        
        async with httpx.AsyncClient() as client:
            res = await client.get(url, headers=self._real_headers, timeout=60)
            if res.status_code != 200:
                raise HTTPException(status_code=500, detail=f"Databricks API Error: {res.text}")

            data = res.json()
            if "serialized_dashboard" not in data:
                raise HTTPException(status_code=500, detail="Invalid Lakeview response: Missing serialized_dashboard")

            try:
                dashboard = json.loads(data["serialized_dashboard"])
                return dashboard
            except json.JSONDecodeError as e:
                logger.error(f"Failed to decode serialized dashboard: {e}")
                raise HTTPException(status_code=500, detail="Failed to parse dashboard metadata")

    async def extract_full_metadata(self, dashboard_id: str) -> Dict[str, Any]:
        """
        Fetches and extracts widgets and their associated SQL queries (Asynchronous).
        Returns a rich structure for the AI Ranking Engine.
        """
        dashboard = await self.fetch_dashboard_json(dashboard_id)
        title = dashboard.get("displayName") or "Databricks Dashboard"
        widgets = self._parse_widgets(dashboard)
        
        return {
            "title": title,
            "widgets": widgets
        }

    def _parse_widgets(self, dashboard: Dict[str, Any]) -> List[Dict[str, Any]]:
        # 1. Map datasets to SQL strings
        dataset_map = {}
        for ds in dashboard.get("datasets", []):
            # Join with newlines for better readability in the viewer
            sql = "\n".join(ds.get("queryLines", []))
            dataset_map[ds.get("name")] = {
                "name": ds.get("displayName"),
                "sql": sql
            }

        # 2. Extract widgets and their connections to datasets
        result = []
        for page in dashboard.get("pages", []):
            for item in page.get("layout", []):
                widget = item.get("widget", {})
                
                # [NEW] Robust dataset connection extraction
                dataset_ids = set()
                
                # Method 1: Standard 'queries' path
                for q in widget.get("queries", []):
                    if isinstance(q, dict):
                        ds_id = q.get("query", {}).get("datasetName")
                        if ds_id: dataset_ids.add(ds_id)
                
                # Method 2: Deep scan spec for dataset references (Fallback)
                def _find_datasets(obj):
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            if k == "datasetName" and isinstance(v, str):
                                dataset_ids.add(v)
                            else:
                                _find_datasets(v)
                    elif isinstance(obj, list):
                        for item in obj:
                            _find_datasets(item)
                
                _find_datasets(widget)
                
                # Get the actual SQL blocks
                sql_blocks = []
                for ds_id in dataset_ids:
                    if ds_id in dataset_map:
                        sql_blocks.append(dataset_map[ds_id]["sql"])

                # Enhanced metadata extraction with fallbacks
                spec = widget.get("spec", {})
                widget_type = spec.get("widgetType") or widget.get("type", "unknown")
                
                # Try multiple title locations
                title = (
                    spec.get("frame", {}).get("title") or 
                    widget.get("displayName") or 
                    widget.get("name") or 
                    f"{widget_type.capitalize()} Visual"
                )

                result.append({
                    "widget_id": widget.get("name") or widget.get("id", "unknown"),
                    "title": title,
                    "type": widget_type,
                    "datasets": sorted(dataset_ids),
                    "sql_queries": sql_blocks
                })

        return result
