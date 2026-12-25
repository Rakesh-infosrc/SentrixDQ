from __future__ import annotations
import os
import json
import logging
import time
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone, timedelta

from app.domain.copilot_models import (
    CopilotQueryRequest, CopilotResponse, CopilotIntent, 
    CopilotContextType, RecommendedAction
)
from app.core.container import get_app_repository, get_incident_repository, get_team_repository
from app.services.risk_engine_v2 import risk_engine_v2
from app.services.dashboard_lineage_service import DashboardLineageService
from app.core.gcp_config import get_gcp_settings

logger = logging.getLogger(__name__)

class AICopilotService:
    def __init__(self):
        settings = get_gcp_settings()
        self.project_id = settings.gcp_project_id
        self.location = settings.gcp_region or "us-central1"
        self.model_id = "gemini-1.5-flash"
        self.client = None
        
        # Simple Cache: (context_id, query) -> (CopilotResponse, expiry)
        self._cache: Dict[tuple, tuple] = {}
        self.cache_ttl = 300 # 5 minutes

        if self.project_id:
            try:
                from google import genai
                from google.oauth2 import service_account

                sa_path = settings.gcp_service_account_json
                credentials = None
                if sa_path and os.path.exists(sa_path):
                    credentials = service_account.Credentials.from_service_account_file(sa_path)

                client_kwargs = {
                    "vertexai": True,
                    "project": self.project_id,
                    "location": self.location,
                }
                if credentials:
                    client_kwargs["credentials"] = credentials

                self.client = genai.Client(**client_kwargs)
            except ImportError:
                logger.warning("Copilot disabled: install google-genai to enable Vertex AI")
            except Exception as e:
                logger.warning("Copilot client init failed: %s", e)
        else:
            logger.info("Copilot disabled: GCP_PROJECT_ID not configured")

        self.lineage_service = DashboardLineageService()

    def process_query(self, request: CopilotQueryRequest) -> CopilotResponse:
        """Main entry point for processing a copilot query."""
        # 1. Check Cache
        cache_key = (request.context_id or "global", request.query.lower().strip())
        if cache_key in self._cache:
            resp, expiry = self._cache[cache_key]
            if time.time() < expiry:
                logger.info(f"Copilot cache hit for {cache_key}")
                return resp

        # 2. Intent Routing (Rule-based first for speed/cost)
        intent = self._detect_intent(request.query)
        logger.info(f"Copilot detected intent: {intent.value} for query: {request.query}")
        
        # 3. Context Gathering (Hybrid: Firestore + BigQuery via Risk Engine)
        context_data = self._gather_context(request, intent)
        
        # 4. Generate Response using Gemini (Structured Output)
        response = self._generate_llm_response(request, intent, context_data)
        
        # 5. Cache result
        self._cache[cache_key] = (response, time.time() + self.cache_ttl)
        
        return response

    def _detect_intent(self, query: str) -> CopilotIntent:
        q = query.lower()
        if any(w in q for w in ["why", "cause", "root", "broken", "failed", "failure", "reason"]):
            return CopilotIntent.RCA
        if any(w in q for w in ["impact", "downstream", "affect", "dashboards", "apps", "who uses"]):
            return CopilotIntent.IMPACT_ANALYSIS
        if any(w in q for w in ["who owns", "owner", "team", "assignee", "assign", "contact"]):
            return CopilotIntent.OWNERSHIP_LOOKUP
        if any(w in q for w in ["sla", "deadline", "breach", "time left", "late"]):
            return CopilotIntent.SLA_ANALYSIS
        if any(w in q for w in ["risk", "critical", "score", "health", "priority"]):
            return CopilotIntent.GOVERNANCE_ADVICE
        return CopilotIntent.GENERAL_QUERY

    def _gather_context(self, request: CopilotQueryRequest, intent: CopilotIntent) -> Dict[str, Any]:
        """Summarizes relevant context based on intent and entity."""
        context = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "query": request.query,
            "intent": intent.value,
            "entity_type": request.context_type.value,
            "entity_id": request.context_id
        }

        # 1. Base Context (Incident/App/Table)
        if request.context_type == CopilotContextType.INCIDENT and request.context_id:
            inc = get_incident_repository().get_incident(request.context_id)
            if inc:
                context["incident"] = self._summarize_incident(inc)
                if inc.app_id:
                    app = get_app_repository().get_app(inc.app_id)
                    if app: context["app"] = self._summarize_app(app)
                
                # Risk Analysis for the specific asset in the incident
                if intent in [CopilotIntent.RCA, CopilotIntent.GOVERNANCE_ADVICE, CopilotIntent.SLA_ANALYSIS]:
                    if inc.table_name and inc.datasource:
                        context["risk"] = risk_engine_v2.get_asset_risk(inc.datasource, inc.table_name)

        elif request.context_type == CopilotContextType.APP and request.context_id:
            app = get_app_repository().get_app(request.context_id)
            if app:
                context["app"] = self._summarize_app(app)
                # Recent failures for this app
                incidents = get_incident_repository().list_incidents(app_id=request.context_id)
                context["recent_app_incidents"] = [self._summarize_incident(i) for i in incidents[:5]]

        # 2. Lineage & Impact Context
        if intent == CopilotIntent.IMPACT_ANALYSIS:
            table_name = None
            if "incident" in context:
                table_name = context["incident"].get("table_name")
            elif request.context_type == CopilotContextType.TABLE:
                table_name = request.context_id
            
            if table_name:
                lineage = self.lineage_service.get_lineage_for_table(table_name)
                context["lineage"] = {
                    "impact_summary": f"Affects {len(lineage.get('dashboards', []))} dashboards and {len(lineage.get('downstream_apps', []))} apps.",
                    "downstream_entities": lineage.get("dashboards", [])[:10]
                }

        # 3. Governance Context (Global High Risk Assets if no specific entity)
        if intent == CopilotIntent.GOVERNANCE_ADVICE and not request.context_id:
            # In a real app, we'd fetch top high-risk assets from the Risk Engine
            context["governance_summary"] = "Currently analyzing global health across 5 critical apps."

        return context

    def _summarize_incident(self, inc: Any) -> Dict[str, Any]:
        return {
            "id": inc.incident_id,
            "title": inc.title,
            "status": inc.status.value,
            "severity": inc.severity.value,
            "table_name": inc.table_name,
            "datasource": inc.datasource,
            "created_at": inc.created_at.isoformat(),
            "sla_status": "BREACHED" if inc.sla_deadline and inc.sla_deadline < datetime.now(timezone.utc) else "HEALTHY",
            "sla_deadline": inc.sla_deadline.isoformat() if inc.sla_deadline else None,
            "last_activity": inc.last_activity_summary
        }

    def _summarize_app(self, app: Any) -> Dict[str, Any]:
        return {
            "id": app.app_id,
            "name": app.name,
            "owner_team": app.owner_team,
            "criticality": app.criticality
        }

    def _generate_llm_response(self, request: CopilotQueryRequest, intent: CopilotIntent, context: Dict[str, Any]) -> CopilotResponse:
        """Calls Gemini with strict guardrails and structured output requirements."""
        
        system_prompt = """
        # ROLE
        You are the 'Data Sentinel Copilot', a specialized expert in enterprise Data Observability (Datadog + ServiceNow for Data).
        
        # STRICT GUARDRAILS (MANDATORY)
        1. GROUNDING: Use ONLY the provided context. If context is missing for a query, say: "I don't have enough data to answer that. Please ensure the incident/app is correctly mapped."
        2. NO HALLUCINATION: Never invent IDs, owners, or metrics.
        3. EXPLAINABILITY: If explaining risk, break it down by frequency, severity, and business impact using the provided risk data.
        4. STRUCTURE: Your output must be valid JSON following the schema provided.
        5. TONE: Professional, concise, and action-oriented.
        """

        prompt = f"""
        # USER QUERY
        {request.query}

        # DETECTED INTENT
        {intent.value}
        
        # CONTEXTUAL EVIDENCE (Grounded Data)
        {json.dumps(context, indent=2)}
        
        # OUTPUT INSTRUCTIONS
        Respond with a JSON object:
        {{
            "summary": "Concise overview of the answer",
            "root_cause": "Detailed technical analysis of what happened (Markdown). If not RCA intent, leave null.",
            "impact": "Analysis of business and downstream impact (Markdown). If not Impact intent, leave null.",
            "recommended_actions": [
                {{ "title": "...", "description": "...", "action_type": "NAVIGATE|API_CALL", "payload": {{}} }}
            ],
            "confidence": 0.0 to 1.0 based on data quality,
            "intent_detected": "{intent.value}",
            "data_sources": ["Firestore", "BigQuery", "RiskEngine"],
            "context_used": {json.dumps(context)}
        }}
        """

        if self.client is None:
            return CopilotResponse(
                summary="AI Copilot is not configured in this deployment (Vertex AI / GCP credentials required).",
                recommended_actions=[
                    RecommendedAction(
                        title="Configure AI Copilot",
                        description="Set GCP_PROJECT_ID and install google-genai for Gemini-backed responses.",
                        action_type="USER_GUIDE",
                    )
                ],
                confidence=0.0,
                intent_detected=intent,
                data_sources=["Fallback System"],
                context_used=context,
            )

        try:
            from google.genai import types

            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                    response_mime_type="application/json",
                )
            )
            
            resp_dict = json.loads(response.text)
            
            # Intent mapping safety
            try:
                detected = CopilotIntent(resp_dict.get("intent_detected", intent.value))
            except ValueError:
                detected = intent

            return CopilotResponse(
                summary=resp_dict.get("summary", "I processed your request but couldn't generate a clear summary."),
                root_cause=resp_dict.get("root_cause"),
                impact=resp_dict.get("impact"),
                recommended_actions=[RecommendedAction(**a) for a in resp_dict.get("recommended_actions", [])],
                confidence=resp_dict.get("confidence", 0.0),
                intent_detected=detected,
                data_sources=resp_dict.get("data_sources", ["AI Intelligence"]),
                context_used=context
            )
        except Exception as e:
            logger.error(f"Copilot LLM generation failed: {e}")
            return CopilotResponse(
                summary="Unable to process your request due to a service error. Showing last known state.",
                recommended_actions=[
                    RecommendedAction(
                        title="View Incident Docs", 
                        description="Access manual documentation for troubleshooting", 
                        action_type="USER_GUIDE"
                    )
                ],
                confidence=0.0,
                intent_detected=intent,
                data_sources=["Fallback System"]
            )

copilot_service = AICopilotService()
