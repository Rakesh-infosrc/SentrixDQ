from datetime import datetime
from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class AccessRequestStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"

class RequestedScope(BaseModel):
    connection_id: Optional[str] = None
    datasources: List[str] = Field(default_factory=list)
    tables: List[str] = Field(default_factory=list)
    dashboards: List[str] = Field(default_factory=list)
    applications: List[str] = Field(default_factory=list)

class AccessRequest(BaseModel):
    request_id: str
    user_id: str
    username: str
    requested_scope: RequestedScope
    status: AccessRequestStatus = AccessRequestStatus.PENDING
    reason: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    admin_comment: Optional[str] = None

class GrantedScope(BaseModel):
    grant_id: str
    user_id: str
    granted_by: str
    scope: RequestedScope
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None
    source_request_id: Optional[str] = None
    is_active: bool = True
