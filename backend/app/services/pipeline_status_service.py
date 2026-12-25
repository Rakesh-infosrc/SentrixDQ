import logging
import json
from typing import Any, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

def get_latest_pipeline_status(ds: str, creds: dict[str, Any], job_id: str) -> tuple[str, Optional[int]]:
    """
    Generic fetcher for latest job/pipeline status across platforms.
    Returns: (status_string, reference_time_ms) — reference time is completion time when available
    (used for rolling 24h freshness in the table scheduler).
    """
    if ds == "databricks":
        from app.services.databricks_job_service import get_latest_job_status
        return get_latest_job_status(creds, job_id)
    
    if ds == "snowflake":
        return _get_snowflake_task_status(creds, job_id)
        
    if ds == "bigquery":
        return _get_bigquery_job_status(creds, job_id)
        
    return "UNKNOWN", None

def _get_snowflake_task_status(creds: dict[str, Any], task_name: str) -> tuple[str, Optional[int]]:
    try:
        import snowflake.connector
        from app.services.integrations.snowflake import normalize_snowflake_payload
        p = normalize_snowflake_payload(creds)
        
        conn = snowflake.connector.connect(
            account=p["account"],
            user=p["user"],
            password=p["password"],
            warehouse=p.get("warehouse"),
            role=p.get("role"),
            database=p.get("database"),
            schema=p.get("schema"),
            timeout=15
        )
        try:
            cur = conn.cursor()
            # Check TASK_HISTORY for the given task_name (job_id). Escape single quotes in task name.
            safe = str(task_name).replace("'", "''")
            sql = (
                "SELECT STATE, COALESCE(COMPLETED_TIME, QUERY_START_TIME) AS ref_ts "
                f"FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(TASK_NAME => '{safe}')) "
                "ORDER BY ref_ts DESC NULLS LAST LIMIT 1"
            )
            cur.execute(sql)
            row = cur.fetchone()
            if not row:
                logger.debug(f"No task history found for Snowflake task {task_name}")
                return "NOT RUN", None
            
            state = row[0]  # SUCCEEDED, FAILED, CANCELLED, etc.
            ref_time = row[1]  # datetime — completion preferred for freshness
            status = "SUCCESS" if state == "SUCCEEDED" else ("FAILED" if state == "FAILED" else state)
            if ref_time is None:
                return status, None
            return status, int(ref_time.timestamp() * 1000)
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Error checking Snowflake task status for {task_name}: {e}")
        return "UNKNOWN", None

def _get_bigquery_job_status(creds: dict[str, Any], job_id: str) -> tuple[str, Optional[int]]:
    try:
        from google.cloud import bigquery
        from google.oauth2 import service_account
        from app.services.integrations.bigquery import normalize_bigquery_payload
        
        p = normalize_bigquery_payload(creds)
        sa_json = p.get("service_account_json")
        if sa_json:
             if isinstance(sa_json, str):
                 info = json.loads(sa_json)
             else:
                 info = sa_json
             credentials = service_account.Credentials.from_service_account_info(info)
             client = bigquery.Client(project=p["project_id"], credentials=credentials)
        else:
             client = bigquery.Client(project=p["project_id"])
             
        try:
            # Try fetching the job directly by ID
            job = client.get_job(job_id)
            if job.state == "DONE":
                status = "SUCCESS" if job.error_result is None else "FAILED"
            else:
                status = "RUNNING"

            ref_time = getattr(job, "ended", None) or job.started
            return status, int(ref_time.timestamp() * 1000) if ref_time else None
        except Exception:
            # If not a job ID, it might be a label. This requires complex INFORMATION_SCHEMA queries
            # which are region-locked. For now, we only support direct Job IDs.
            logger.info(f"BigQuery job {job_id} not found by ID. Label search not implemented.")
            return "NOT RUN", None
            
    except Exception as e:
        logger.error(f"Error checking BigQuery job status for {job_id}: {e}")
        return "UNKNOWN", None
