import logging
import httpx
from typing import Any, List, Dict
from fastapi import HTTPException

logger = logging.getLogger(__name__)

class LookerConnector:
    """
    Looker Connector leveraging Looker API.
    Provides access to LookML metadata and dashboard definitions (Asynchronous).
    """

    def __init__(self, base_url: str, client_id: str, client_secret: str):
        self.base_url = base_url.rstrip('/')
        self.client_id = client_id
        self.client_secret = client_secret
        self.access_token = None

    async def _authenticate(self):
        """Authenticates with Looker API (Asynchronous)."""
        url = f"{self.base_url}/login"
        data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }
        try:
            async with httpx.AsyncClient() as client:
                res = await client.post(url, data=data, timeout=15)
                if res.status_code != 200:
                    logger.error(f"Looker Auth Failed: {res.text}")
                    raise HTTPException(status_code=401, detail="Looker Authentication Failed")
                self.access_token = res.json().get("access_token")
        except Exception as e:
            logger.error(f"Looker Auth Exception: {e}")
            raise HTTPException(status_code=500, detail="Looker Connection Error")

    async def fetch_dashboards(self) -> List[Dict[str, str]]:
        """List dashboards from Looker (Asynchronous)."""
        if not self.access_token:
            await self._authenticate()
        
        headers = {"Authorization": f"token {self.access_token}"}
        url = f"{self.base_url}/dashboards"
        
        try:
            async with httpx.AsyncClient() as client:
                res = await client.get(url, headers=headers, timeout=20)
                if res.status_code != 200:
                    logger.error(f"Failed to fetch Looker dashboards: {res.text}")
                    return []
                
                return [
                    {
                        "title": d.get("title"),
                        "id": str(d.get("id")),
                        "label": d.get("title"),
                        "value": str(d.get("id"))
                    }
                    for d in res.json()
                ]
        except Exception as e:
            logger.error(f"Error fetching Looker dashboards: {e}")
            return []

    async def extract_full_metadata(self, dashboard_id: str) -> Dict[str, Any]:
        """
        Extracts widgets (Looker elements) and their underlying SQL/LookML context (Asynchronous).
        Returns matching structure for the KPI service.
        """
        if not self.access_token:
            await self._authenticate()
            
        headers = {"Authorization": f"token {self.access_token}"}
        url = f"{self.base_url}/dashboards/{dashboard_id}"
        
        async with httpx.AsyncClient() as client:
            res = await client.get(url, headers=headers, timeout=25)
            if res.status_code != 200:
                raise HTTPException(status_code=500, detail=f"Looker API Error: {res.text}")

            dashboard = res.json()
            widgets = []
            
            for element in dashboard.get("dashboard_elements", []):
                query = element.get("query")
                if not query:
                    continue
                    
                widgets.append({
                    "widget_id": str(element.get("id")),
                    "title": element.get("title") or "Unnamed Widget",
                    "type": element.get("type"),
                    "datasets": [query.get("model", "unknown")],
                    "sql_queries": [f"SELECT {', '.join(query.get('fields', []))} FROM {query.get('view')}"] 
                })
                
            return {
                "title": dashboard.get("title") or "Looker Dashboard",
                "widgets": widgets
            }
