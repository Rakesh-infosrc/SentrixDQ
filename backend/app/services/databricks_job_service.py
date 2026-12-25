import logging
import requests
from typing import Any, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

def _normalize_hostname(host: str) -> str:
    """Normalize Databricks hostname to base URL."""
    h = host.strip()
    if not h.startswith("http"):
        h = f"https://{h}"
    parsed = urlparse(h)
    return f"{parsed.scheme}://{parsed.netloc}"

def get_latest_job_status(creds: dict[str, Any], job_id: str) -> tuple[str, Optional[int]]:
    """
    Fetch the latest job run status and a reference timestamp (ms) from Databricks API.
    For finished runs, uses end_time when present so freshness reflects completion.
    Returns: (status_string, reference_time_ms)
    Statuses: SUCCESS, FAILED, TIMEDOUT, RUNNING, NOT RUN, UNKNOWN
    """
    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    
    if not host or not token:
        logger.warning("Missing Databricks credentials for job status check")
        return "UNKNOWN", None

    base_url = _normalize_hostname(host)
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # GET /api/2.1/jobs/runs/list?job_id=<job_id>&limit=1
        url = f"{base_url}/api/2.1/jobs/runs/list"
        params = {"job_id": job_id, "limit": 1}
        response = requests.get(url, headers=headers, params=params, timeout=15)
        
        if response.status_code == 200:
            data = response.json()
            runs = data.get("runs", [])
            if not runs:
                logger.info(f"No runs found for Databricks job {job_id}")
                return "NOT RUN", None
            
            latest_run = runs[0]
            start_ts = latest_run.get("start_time")
            end_ts = latest_run.get("end_time")
            state = latest_run.get("state", {})
            result_state = state.get("result_state")  # SUCCESS, FAILED, TIMEDOUT, etc.
            life_cycle_state = state.get("life_cycle_state")  # PENDING, RUNNING, TERMINATING, TERMINATED, ...

            if life_cycle_state in ["PENDING", "RUNNING", "TERMINATING"]:
                return "RUNNING", start_ts

            # For finished runs, prefer end_time so freshness reflects completion, not run start.
            ref_ts = end_ts if end_ts else start_ts
            return (result_state or life_cycle_state or "UNKNOWN"), ref_ts
        else:
            logger.warning(f"Failed to fetch Databricks job status: {response.status_code} - {response.text}")
            return "UNKNOWN", None
    except Exception as e:
        logger.error(f"Error checking Databricks job status: {e}")
        return "UNKNOWN", None
