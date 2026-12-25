from __future__ import annotations
import logging
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Query, Depends

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.core.container import get_app_repository, get_incident_repository, get_team_repository
from app.services.rbac_scope_service import RbacScopeService
from app.services.platform.store_factory import get_summary_store
from app.core.config import get_settings

router = APIRouter(prefix="/search", tags=["search"])
logger = logging.getLogger(__name__)

@router.get("/global")
def global_search(
    query: str = Query(..., min_length=2),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Unified search across incidents, apps, teams, and tables.
    Ranking: ID Match > Exact Match > Tag Match > Partial Match.
    """
    q = query.strip().lower()
    results = []
    
    # 1. Search Incidents (by ID, Title, Table)
    incidents = get_incident_repository().list_incidents()
    for inc in incidents:
        score = 0
        if q == inc.incident_id.lower(): score = 100
        elif q in inc.title.lower(): score = 80
        elif q in inc.table_name.lower(): score = 60
        elif any(q in t.lower() for t in inc.tags): score = 40
        
        if score > 0:
            results.append({
                "type": "incident",
                "id": inc.incident_id,
                "title": inc.title,
                "subtitle": f"{inc.datasource}.{inc.table_name}",
                "status": inc.status,
                "score": score,
                "url": f"/incidents/{inc.incident_id}"
            })

    # 2. Search Apps
    apps = get_app_repository().list_apps()
    for app in apps:
        if not RbacScopeService.application_visible_to_user(current_user, app):
            continue
        score = 0
        if q == app.name.lower(): score = 95
        elif q in app.name.lower(): score = 75
        elif any(q in t.lower() for t in app.tags): score = 35
        
        if score > 0:
            results.append({
                "type": "app",
                "id": app.app_id,
                "title": app.name,
                "subtitle": f"{len(app.table_refs)} tables",
                "score": score,
                "url": f"/apps/{app.app_id}"
            })

    # 3. Search Teams
    teams = get_team_repository().list_teams()
    for team in teams:
        score = 0
        if q == team.name.lower(): score = 90
        elif q in team.name.lower(): score = 70
        
        if score > 0:
            results.append({
                "type": "team",
                "id": team.team_id,
                "title": team.name,
                "subtitle": f"{len(team.members)} members",
                "score": score,
                "url": f"/teams/{team.team_id}"
            })

    # 4. Search Tables (from Summary Store)
    env = get_settings().environment.value
    summaries = []
    for ds in ["snowflake", "databricks", "bigquery"]:
        summaries.extend(get_summary_store().list_summaries(env, ds))
        
    for s in summaries:
        score = 0
        tname = s.get("table_name", "").lower()
        if q == tname.split('.')[-1]: score = 85
        elif q in tname: score = 55
        
        if score > 0:
            results.append({
                "type": "table",
                "id": f"{s.get('datasource')}:{s.get('table_name')}",
                "title": s.get("table_name").split('.')[-1],
                "subtitle": f"{s.get('datasource')} | {s.get('table_name')}",
                "score": score,
                "url": f"/tables/{s.get('datasource')}/{s.get('table_name')}"
            })

    # Deduplicate and sort by score
    # Use ID + Type for uniqueness
    seen = set()
    final_results = []
    for r in sorted(results, key=lambda x: x["score"], reverse=True):
        key = f"{r['type']}:{r['id']}"
        if key not in seen:
            final_results.append(r)
            seen.add(key)
            
    return {
        "query": query,
        "count": len(final_results),
        "results": final_results[:20] # Limit to top 20
    }
