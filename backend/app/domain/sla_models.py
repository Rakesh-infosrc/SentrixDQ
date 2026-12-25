from datetime import datetime
from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class SLATargetType(str, Enum):
    TTD = "TTD" # Time to Detect
    TTR = "TTR" # Time to Resolve
    UPTIME = "UPTIME" # Platform/Data Uptime
    HEALTH = "HEALTH" # Minimum Health Score

class SLAPriority(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

class SLATarget(BaseModel):
    target_type: SLATargetType
    threshold_minutes: Optional[int] = None # For TTD/TTR
    min_value: Optional[float] = None # For HEALTH/UPTIME
    grace_period_minutes: int = 0

class SLAConfig(BaseModel):
    sla_id: str
    name: str
    description: Optional[str] = None
    app_id: str # Link to Application
    targets: List[SLATarget]
    notification_channels: List[str] = ["EMAIL"]
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class SLABreach(BaseModel):
    breach_id: str
    sla_id: str
    app_id: str
    incident_id: Optional[str] = None
    target_type: SLATargetType
    actual_value: float
    threshold_value: float
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    is_acknowledged: bool = False

class SLAMetrics(BaseModel):
    app_id: str
    avg_ttd_minutes: float = 0.0
    avg_ttr_minutes: float = 0.0
    sla_compliance_rate: float = 100.0 # Percentage of incidents meeting SLA
    breach_count_last_30d: int = 0
    last_updated: datetime = Field(default_factory=datetime.utcnow)
