"""API routes for Databricks Lakebase Postgres copy-on-write branching, diff, and promotion."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.dependencies import get_current_user
from app.core.request_context import get_active_lakebase_branch
from app.domain.auth_models import User
from app.providers.databricks import lakebase
from app.services.actions_engine import save_action, DQActionConfig
from app.services.config_store import save_table_config, validate_table_config

router = APIRouter(prefix="/lakebase", tags=["lakebase"])


class CreateBranchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    branch_id: str = Field(..., min_length=1, max_length=63)
    source_branch: str = Field(default="production", min_length=1, max_length=63)
    ttl_seconds: int | None = Field(default=86400, ge=60, le=2592000)


class PromoteBranchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_branch: str = Field(default="production", min_length=1, max_length=63)


@router.get("/status")
def get_lakebase_status(
    branch: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return active Lakebase branch connectivity, latency, and Postgres metadata."""
    target_branch = branch or get_active_lakebase_branch()
    hc = lakebase.healthcheck(branch=target_branch)
    return {
        **hc,
        "active_branch": target_branch,
        "configured": lakebase.is_lakebase_configured(),
    }


@router.get("/branches")
def get_lakebase_branches(
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List Lakebase branches for the configured project."""
    active_branch = get_active_lakebase_branch()
    if not lakebase.is_lakebase_configured():
        return {"configured": False, "active_branch": active_branch, "branches": []}
    try:
        branches = lakebase.list_branches()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to list Lakebase branches: {exc}") from exc
    return {
        "configured": True,
        "active_branch": active_branch,
        "branches": branches,
    }


@router.post("/branches")
def create_lakebase_branch(
    body: CreateBranchRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Fork a new copy-on-write Lakebase branch from `source_branch`."""
    try:
        created = lakebase.create_branch(
            body.branch_id,
            source_branch=body.source_branch,
            ttl_seconds=body.ttl_seconds,
        )
        # Ensure sentrixdq schema is ready and record audit event on production
        try:
            lakebase.ensure_branch_schema(branch=created["branch_id"])
            lakebase.record_branch_audit(
                actor=current_user.username,
                action="CREATE_BRANCH",
                source_branch=created["source_branch"],
                target_branch=created["branch_id"],
                details={"ttl_seconds": body.ttl_seconds},
                branch="production",
            )
        except Exception:
            pass
        return created
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to create Lakebase branch: {exc}") from exc


@router.delete("/branches/{branch_id}")
def delete_lakebase_branch(
    branch_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete a non-production Lakebase branch."""
    try:
        res = lakebase.delete_branch(branch_id)
        try:
            lakebase.record_branch_audit(
                actor=current_user.username,
                action="DELETE_BRANCH",
                source_branch=branch_id,
                target_branch="production",
                details={},
                branch="production",
            )
        except Exception:
            pass
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to delete Lakebase branch: {exc}") from exc


@router.get("/branches/{branch_id}/diff")
def diff_lakebase_branch(
    branch_id: str,
    base: str = Query(default="production"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare DQ rule configs and action policies between `branch_id` and `base`."""
    env = get_settings().environment.value
    try:
        return lakebase.diff_branches(branch_id, base, env=env)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to diff Lakebase branches: {exc}") from exc


@router.post("/branches/{branch_id}/promote")
def promote_lakebase_branch(
    branch_id: str,
    body: PromoteBranchRequest | None = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Promote validated DQ rules and gate policies from `branch_id` to `production`."""
    env = get_settings().environment.value
    target = (body.target_branch if body else "production") or "production"
    try:
        result = lakebase.promote_branch(
            branch_id,
            target,
            actor=current_user.username,
            env=env,
        )
        # Also sync promoted configs into primary Delta/JSON stores when promoting to production
        if target == "production":
            for row in lakebase.list_branch_table_configs(env, branch=branch_id):
                cfg_json = row.get("config_json")
                if isinstance(cfg_json, dict):
                    try:
                        save_table_config(validate_table_config(cfg_json))
                    except Exception:
                        pass
            for act in lakebase.list_branch_action_policies(branch=branch_id):
                try:
                    save_action(DQActionConfig(**act))
                except Exception:
                    pass
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to promote Lakebase branch: {exc}") from exc


@router.get("/audit")
def get_lakebase_audit(
    limit: int = Query(default=30, ge=1, le=200),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List recent Lakebase branch creation, deletion, and promotion audit events."""
    if not lakebase.is_lakebase_configured():
        return {"items": []}
    try:
        return {"items": lakebase.list_branch_audit(limit=limit, branch="production")}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to load Lakebase audit log: {exc}") from exc
