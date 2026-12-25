import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel

from app.domain.auth_models import User, UserRole
from app.domain.access_models import AccessRequest, AccessRequestStatus, RequestedScope, GrantedScope
from app.core.container import get_access_repository, get_user_repository
from app.core.dependencies import get_current_user, require_admin, require_super_admin
from app.services.audit_service import audit_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/access", tags=["access"])

class RequestCreateBody(BaseModel):
    requested_scope: RequestedScope
    reason: Optional[str] = None
    duration_days: Optional[int] = 7

class ReviewBody(BaseModel):
    status: AccessRequestStatus
    admin_comment: Optional[str] = None
    granted_duration_days: Optional[int] = None

@router.post("/request", response_model=AccessRequest)
async def create_access_request(
    body: RequestCreateBody,
    current_user: User = Depends(get_current_user)
):
    request_id = f"req_{uuid.uuid4().hex[:8]}"
    expires_at = None
    if body.duration_days:
        expires_at = datetime.now(timezone.utc) + timedelta(days=body.duration_days)
    
    request = AccessRequest(
        request_id=request_id,
        user_id=current_user.user_id,
        username=current_user.username,
        requested_scope=body.requested_scope,
        status=AccessRequestStatus.PENDING,
        reason=body.reason,
        created_at=datetime.now(timezone.utc),
        expires_at=expires_at
    )
    
    created = get_access_repository().create_request(request)
    
    audit_service.log_activity(
        user=current_user,
        action="REQUEST_ACCESS",
        resource_type="ACCESS_REQUEST",
        resource_id=request_id,
        details={"scope": body.requested_scope.model_dump(), "reason": body.reason}
    )
    
    return created

@router.get("/requests", response_model=List[AccessRequest])
async def list_access_requests(
    status: Optional[AccessRequestStatus] = None,
    user_id: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    return get_access_repository().list_requests(status=status, user_id=user_id)

@router.post("/requests/{request_id}/review", response_model=AccessRequest)
async def review_access_request(
    request_id: str,
    body: ReviewBody,
    current_user: User = Depends(require_admin)
):
    request = get_access_repository().get_request(request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    if request.status != AccessRequestStatus.PENDING:
        raise HTTPException(status_code=400, detail=f"Request is already {request.status}")
    
    updates = {
        "status": body.status.value,
        "reviewed_by": current_user.username,
        "reviewed_at": datetime.now(timezone.utc),
        "admin_comment": body.admin_comment
    }
    
    if body.status == AccessRequestStatus.APPROVED:
        # Create a GrantedScope record
        grant_id = f"grant_{uuid.uuid4().hex[:8]}"
        
        # Override expiry if admin specified a duration
        expires_at = request.expires_at
        if body.granted_duration_days:
            expires_at = datetime.now(timezone.utc) + timedelta(days=body.granted_duration_days)
        
        grant = GrantedScope(
            grant_id=grant_id,
            user_id=request.user_id,
            granted_by=current_user.username,
            scope=request.requested_scope,
            expires_at=expires_at,
            source_request_id=request_id,
            is_active=True
        )
        get_access_repository().create_grant(grant)
        updates["expires_at"] = expires_at
        
    get_access_repository().update_request(request_id, updates)
    
    audit_service.log_activity(
        user=current_user,
        action=f"REVIEW_ACCESS_{body.status}",
        resource_type="ACCESS_REQUEST",
        resource_id=request_id,
        details={"admin_comment": body.admin_comment, "reviewer": current_user.username}
    )
    
    return get_access_repository().get_request(request_id)

@router.get("/my-requests", response_model=List[AccessRequest])
async def list_my_requests(current_user: User = Depends(get_current_user)):
    return get_access_repository().list_requests(user_id=current_user.user_id)

@router.get("/explain")
async def explain_my_access(current_user: User = Depends(get_current_user)):
    """Decompose the current user's access sources."""
    from app.services.rbac_scope_service import RbacScopeService
    return RbacScopeService.explain_access(current_user)

@router.get("/reviews")
async def list_access_reviews(current_user: User = Depends(require_admin)):
    """List all active granted scopes for admin review."""
    grants = []
    # This is a bit inefficient for v1, but gets the job done
    # In a larger system, we'd query by user_id directly or have a reverse index
    users = get_user_repository().list_users(caller_role=UserRole.SUPER_ADMIN)
    for u in users:
        active = get_access_repository().list_active_grants_for_user(u.user_id)
        for g in active:
            grants.append({
                "grant": g,
                "user": {"username": u.username, "user_id": u.user_id}
            })
    return grants

@router.post("/reviews/revoke")
async def bulk_revoke_access(
    grant_ids: List[str],
    current_user: User = Depends(require_admin)
):
    """Bulk revoke active grants."""
    for gid in grant_ids:
        get_access_repository().deactivate_grant(gid)
        
    audit_service.log_activity(
        user=current_user,
        action="BULK_REVOKE_ACCESS",
        resource_type="GRANTED_SCOPE",
        resource_id="MULTIPLE",
        details={"grant_ids": grant_ids}
    )
    return {"message": f"Successfully revoked {len(grant_ids)} grants."}
