from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field

class UserRole(str, Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    USER = "USER"

class UserScope(BaseModel):
    user_id: str
    allowed_datasources: List[str] = Field(default_factory=list)  # Legacy — colon-delimited scope strings
    allowed_connections: List[str] = Field(default_factory=list)   # Connection-level access
    allowed_tables: List[str] = Field(default_factory=list)        # Table-level access
    allowed_dashboards: List[str] = Field(default_factory=list)    # Dashboard-level access
    org_id: Optional[str] = None  # To partition scopes
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class User(BaseModel):
    user_id: str
    username: str
    email: str
    password_hash: str
    name: str
    role: UserRole
    is_active: bool = True
    org_id: Optional[str] = "root"  # Department/Organization ID for isolation
    team_ids: List[str] = Field(default_factory=list) # Member of these teams
    # Application-centric ownership: user may be assigned to multiple applications for routing/RBAC inheritance
    assigned_application_ids: List[str] = Field(default_factory=list)
    managed_by: Optional[str] = None  # Username of the Admin who created this user
    created_by: Optional[str] = None  # Alias for managed_by — hierarchical ownership
    allowed_datasources: List[str] = Field(default_factory=list)
    allowed_connections: List[str] = Field(default_factory=list)
    allowed_tables: List[str] = Field(default_factory=list)
    allowed_dashboards: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_login: Optional[datetime] = None

class LoginRequest(BaseModel):
    username: str
    password: str
    role: Optional[UserRole] = None  # Enforcement: must match user role if provided from UI

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: UserRole
    username: str
    allowed_datasources: List[str]
    allowed_connections: List[str] = Field(default_factory=list)
    allowed_tables: List[str] = Field(default_factory=list)
    allowed_dashboards: List[str] = Field(default_factory=list)
    team_ids: List[str] = Field(default_factory=list)

class AuditLog(BaseModel):
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    username: str
    action: str  # "CREATED", "UPDATED", "DELETED", "RUN", "LOGIN"
    object_type: str  # "USER", "DQ_RULE", "ANOMALY_RULE", "CONNECTION"
    object_id: str
    details: str

class SessionRecord(BaseModel):
    session_id: str
    user_id: str
    username: str
    last_activity: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime
    created_at: datetime = Field(default_factory=datetime.utcnow)
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None
