from __future__ import annotations
import uuid
import json
import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
from sqlalchemy import select, insert, update

logger = logging.getLogger(__name__)

class JobStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

class AnalysisJobStore:
    _instance = None
    _jobs: Dict[str, Dict[str, Any]] = {} # Cache for active/fast access

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(AnalysisJobStore, cls).__new__(cls)
        return cls._instance

    def _get_db_tools(self):
        from app.services.results_store import get_engine, kpi_analysis_jobs, init_db
        init_db()
        return get_engine(), kpi_analysis_jobs

    def create_job(self, datasource: str, connection_id: str, dashboard_id: str) -> str:
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        
        job_data = {
            "id": job_id,
            "status": JobStatus.PENDING,
            "datasource": datasource,
            "connection_id": connection_id,
            "dashboard_id": dashboard_id,
            "created_at": now,
            "updated_at": now,
            "result": None,
            "error": None,
            "progress_step": 0,
            "total_steps": 10
        }
        
        # Persist to SQLite
        # Persist to SQLite with transactional guarantee
        try:
            engine, table = self._get_db_tools()
            with engine.begin() as conn:
                conn.execute(
                    insert(table).values(
                        job_id=job_id,
                        datasource=datasource,
                        connection_id=connection_id,
                        dashboard_id=dashboard_id,
                        status=JobStatus.PENDING.value if hasattr(JobStatus.PENDING, 'value') else str(JobStatus.PENDING),
                        created_at=now,
                        updated_at=now,
                        progress_step=0
                    )
                )
        except Exception as e:
            logger.error(f"Critical persistence failure for job {job_id}: {e}")
            # Even if DB fails, cache it for the current worker's immediate response
            self._jobs[job_id] = job_data

        self._jobs[job_id] = job_data
        return job_id

    def update_job(self, job_id: str, status: Optional[JobStatus] = None, result: Any = None, error: str = None, progress_step: int = None):
        # Update Cache
        if job_id in self._jobs:
            if status: self._jobs[job_id]["status"] = status
            if result: self._jobs[job_id]["result"] = result
            if error: self._jobs[job_id]["error"] = error
            if progress_step is not None: self._jobs[job_id]["progress_step"] = progress_step
            self._jobs[job_id]["updated_at"] = datetime.now(timezone.utc).isoformat()
        
        # Persist Update
        try:
            engine, table = self._get_db_tools()
            values = {"updated_at": datetime.now(timezone.utc).isoformat()}
            if status: values["status"] = status.value if hasattr(status, "value") else str(status)
            if result: values["result_json"] = json.dumps(result)
            if error: values["error"] = error
            if progress_step is not None: values["progress_step"] = progress_step
            
            with engine.connect() as conn:
                conn.execute(
                    update(table).where(table.c.job_id == job_id).values(**values)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to update persisted job {job_id}: {e}")

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        if job_id in self._jobs:
            return self._jobs[job_id]
            
        # Try Load from DB
        try:
            engine, table = self._get_db_tools()
            with engine.connect() as conn:
                row = conn.execute(select(table).where(table.c.job_id == job_id)).mappings().first()
                if row:
                    job = self._map_row_to_job(row)
                    self._jobs[job_id] = job # Cache it
                    return job
        except Exception as e:
            logger.error(f"Failed to fetch job {job_id} from DB: {e}")
            
        return None

    def list_jobs_for_connection(self, connection_id: str) -> list[Dict[str, Any]]:
        # For simplicity, we mostly use DB for this global lookup
        try:
            engine, table = self._get_db_tools()
            with engine.connect() as conn:
                rows = conn.execute(select(table).where(table.c.connection_id == connection_id)).mappings().all()
                return [self._map_row_to_job(r) for r in rows]
        except Exception as e:
            logger.error(f"Failed to list jobs for connection {connection_id}: {e}")
            return [j for j in self._jobs.values() if j["connection_id"] == connection_id]

    def list_completed_jobs(self) -> list[Dict[str, Any]]:
        """List all successfully completed analysis jobs from DB."""
        try:
            engine, table = self._get_db_tools()
            with engine.connect() as conn:
                rows = conn.execute(select(table).where(table.c.status == JobStatus.COMPLETED.value)).mappings().all()
                return [self._map_row_to_job(r) for r in rows]
        except Exception as e:
            logger.error(f"Failed to list completed jobs from DB: {e}")
            return [j for j in self._jobs.values() if j["status"] == JobStatus.COMPLETED]

    def _map_row_to_job(self, row: Any) -> Dict[str, Any]:
        status_val = row["status"]
        if hasattr(status_val, "value"):
            status_val = status_val.value
        
        return {
            "id": row["job_id"],
            "status": str(status_val),
            "datasource": row["datasource"],
            "connection_id": row["connection_id"],
            "dashboard_id": row["dashboard_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error": row["error"],
            "progress_step": row["progress_step"],
            "total_steps": 10
        }

job_store = AnalysisJobStore()
