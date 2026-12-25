from __future__ import annotations
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from enum import Enum

class CopilotIntent(str, Enum):
    RCA = "RCA"
    IMPACT_ANALYSIS = "IMPACT_ANALYSIS"
    OWNERSHIP_LOOKUP = "OWNERSHIP_LOOKUP"
    GOVERNANCE_ADVICE = "GOVERNANCE_ADVICE"
    SLA_ANALYSIS = "SLA_ANALYSIS"
    GENERAL_QUERY = "GENERAL_QUERY"

class CopilotContextType(str, Enum):
    INCIDENT = "incident"
    APP = "app"
    TABLE = "table"
    TEAM = "team"
    GLOBAL = "global"

class CopilotQueryRequest(BaseModel):
    query: str
    context_id: Optional[str] = None
    context_type: CopilotContextType = CopilotContextType.GLOBAL
    history: Optional[List[Dict[str, str]]] = []

class RecommendedAction(BaseModel):
    title: str
    description: str
    action_type: str # e.g., "NAVIGATE", "API_CALL", "USER_GUIDE"
    payload: Optional[Dict[str, Any]] = None

class CopilotResponse(BaseModel):
    summary: str
    root_cause: Optional[str] = None
    impact: Optional[str] = None
    recommended_actions: List[RecommendedAction] = []
    confidence: float = Field(..., ge=0, le=1)
    intent_detected: CopilotIntent
    data_sources: List[str] = [] # e.g., ["Firestore", "BigQuery"]
    context_used: Dict[str, Any] = {}
