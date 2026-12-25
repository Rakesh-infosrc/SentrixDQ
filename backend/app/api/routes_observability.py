from __future__ import annotations
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query

from app.core.dependencies import get_current_user, require_super_admin
from app.domain.auth_models import User
from app.domain.observability_models import App, AppCreate, Team, TeamCreate
from app.core.container import get_app_repository, get_team_repository

router = APIRouter(prefix="/observability", tags=["observability"])


# Teams API (mutations: super admin only — aligns with /api/teams)
@router.post("/teams", response_model=Team, status_code=status.HTTP_201_CREATED)
async def create_team(
    request: TeamCreate,
    current_user: User = Depends(require_super_admin),
):
    team = Team(
        team_id=f"TEAM-{uuid.uuid4().hex[:8].upper()}",
        **request.model_dump(),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    return get_team_repository().create_team(team)


@router.get("/teams", response_model=List[Team])
async def list_teams(
    member_email: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    return get_team_repository().list_teams(member_email=member_email)


@router.get("/teams/{team_id}", response_model=Team)
async def get_team(team_id: str, current_user: User = Depends(get_current_user)):
    team = get_team_repository().get_team(team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    return team


# Apps API (mutations: super admin only — aligns with /api/applications)
@router.post("/apps", response_model=App, status_code=status.HTTP_201_CREATED)
async def create_app(
    request: AppCreate,
    current_user: User = Depends(require_super_admin),
):
    app = App(
        app_id=f"APP-{uuid.uuid4().hex[:8].upper()}",
        **request.model_dump(),
        health_score=100.0,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    return get_app_repository().create_app(app)


@router.get("/apps", response_model=List[App])
async def list_apps(
    team_id: Optional[str] = Query(None),
    tags: Optional[List[str]] = Query(None),
    current_user: User = Depends(get_current_user),
):
    return get_app_repository().list_apps(team_id=team_id, tags=tags)


@router.get("/apps/{app_id}", response_model=App)
async def get_app(app_id: str, current_user: User = Depends(get_current_user)):
    app = get_app_repository().get_app(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    return app
