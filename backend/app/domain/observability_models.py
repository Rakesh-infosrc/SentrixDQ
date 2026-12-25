from __future__ import annotations
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TableRef(BaseModel):
    connection_id: str = Field(..., min_length=1)
    datasource: str = Field(..., min_length=1)
    table_name: str = Field(..., min_length=1)

    @field_validator("connection_id", "datasource", "table_name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        s = (value or "").strip()
        if not s:
            raise ValueError("Value cannot be empty.")
        return s

class App(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    app_id: str
    name: str
    description: Optional[str] = None
    connection_id: str
    health_score: float = 100.0
    risk_score: float = 0.0 # Peak Risk
    avg_risk_score: float = 0.0 # Weighted Average
    incident_count: int = 0
    total_tables_count: int = 0
    monitored_tables_count: int = 0
    team_owner_id: Optional[str] = None
    # Application-centric ownership
    application_member_ids: List[str] = Field(default_factory=list)
    application_owner_ids: List[str] = Field(default_factory=list)
    # Optional future extension: explicit per-user roles inside the app (store as list of dicts)
    application_roles: List[dict] = Field(default_factory=list)
    tags: List[str] = [] # key:value
    table_refs: List[TableRef] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @field_validator("table_refs", mode="before")
    @classmethod
    def _coerce_legacy_table_refs(cls, value, info):
        if not isinstance(value, list):
            return value
        connection_id = ""
        if info.data:
            connection_id = str(info.data.get("connection_id") or "").strip()
        out = []
        for item in value:
            if isinstance(item, str):
                if ":" not in item:
                    continue
                ds, table_name = item.split(":", 1)
                if connection_id:
                    out.append(
                        {
                            "connection_id": connection_id,
                            "datasource": ds,
                            "table_name": table_name,
                        }
                    )
            else:
                out.append(item)
        return out

    @field_validator("table_refs")
    @classmethod
    def _validate_single_connection(cls, refs: List[TableRef], info) -> List[TableRef]:
        connection_id = str(info.data.get("connection_id") or "").strip() if info.data else ""
        if not connection_id:
            raise ValueError("connection_id is required for applications.")
        bad_refs = [r for r in refs if r.connection_id != connection_id]
        if bad_refs:
            raise ValueError("All table_refs must use the application's connection_id.")
        return refs

class Team(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    team_id: str
    name: str
    description: Optional[str] = None
    connection_id: str  # REQUIRED (no null)
    
    member_ids: List[str] = Field(default_factory=list) # user_ids
    app_ids: List[str] = Field(default_factory=list)    # linked applications
    
    tags: List[str] = Field(default_factory=list) # key:value
    allowed_connections: List[str] = Field(default_factory=list)
    allowed_tables: List[str] = Field(default_factory=list)
    allowed_dashboards: List[str] = Field(default_factory=list)
    
    created_at: datetime
    updated_at: datetime

class TeamMetrics(BaseModel):
    members_count: int = 0
    applications_count: int = 0
    active_incidents: int = 0
    sla_breaches: int = 0
    health_score: float = 100.0
    # Workload engine (enterprise ops)
    open_incidents: int = 0
    active_p1_count: int = 0
    avg_mttr_minutes: float = 0.0
    workload_score: float = 0.0
    workload_state: str = "HEALTHY"  # HEALTHY|LOADED|OVERLOADED

class AppCreate(BaseModel):
    name: str
    description: Optional[str] = None
    team_owner_id: Optional[str] = None
    connection_id: str = Field(..., min_length=1)
    application_member_ids: List[str] = Field(default_factory=list)
    application_owner_ids: List[str] = Field(default_factory=list)
    tags: List[str] = []
    table_refs: List[TableRef] = Field(default_factory=list)

    @field_validator("connection_id")
    @classmethod
    def _strip_connection_id(cls, value: str) -> str:
        s = (value or "").strip()
        if not s:
            raise ValueError("connection_id is required.")
        return s

    @field_validator("table_refs")
    @classmethod
    def _validate_table_refs_connection(cls, refs: List[TableRef], info) -> List[TableRef]:
        connection_id = str(info.data.get("connection_id") or "").strip() if info.data else ""
        if refs and any(r.connection_id != connection_id for r in refs):
            raise ValueError("All table_refs must belong to the selected application connection.")
        return refs

class TeamCreate(BaseModel):
    name: str
    description: Optional[str] = None
    connection_id: str  # Mandatory
    member_ids: List[str] = Field(default_factory=list)
    app_ids: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    allowed_connections: List[str] = Field(default_factory=list)
    allowed_tables: List[str] = Field(default_factory=list)
    allowed_dashboards: List[str] = Field(default_factory=list)

class TeamUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    member_ids: Optional[List[str]] = None
    app_ids: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    allowed_connections: Optional[List[str]] = None
    allowed_tables: Optional[List[str]] = None
    allowed_dashboards: Optional[List[str]] = None


class AppUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    team_owner_id: Optional[str] = None
    application_member_ids: Optional[List[str]] = None
    application_owner_ids: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    table_refs: Optional[List[TableRef]] = None
