from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from app.domain.auth_models import User, UserRole, LoginRequest, TokenResponse, AuditLog, SessionRecord
from app.services.auth_service import AuthService, ACCESS_TOKEN_EXPIRE_MINUTES, COOKIE_SECURE, COOKIE_SAMESITE
from app.services.rbac_scope_service import RbacScopeService
from app.core.container import get_app_repository
from app.core.container import get_user_repository
from app.core.dependencies import get_current_user, invalidate_session_cache
import uuid
from datetime import datetime, timedelta, timezone

router = APIRouter(prefix="/auth", tags=["auth"])


def _role_value(role: UserRole | str | None) -> str:
    if role is None:
        return ""
    return role.value if hasattr(role, "value") else str(role)


def _login_role_matches(requested: UserRole | None, actual: UserRole) -> bool:
    """UI role tile must match the account's stored role (SUPER_ADMIN ≠ ADMIN)."""
    if not requested:
        return True
    return _role_value(requested).upper() == _role_value(actual).upper()


def _scope_for_token(user: User) -> dict:
    """
    Scopes returned to the client must match effective RBAC (user + team + application inheritance).
    Raw ``user_scopes`` documents alone omit inherited connections/tables, which breaks connection pickers.
    """
    eff = RbacScopeService.get_effective_scopes(user)
    return {
        "allowed_datasources": eff.get("datasources") or [],
        "allowed_connections": eff.get("connections") or [],
        "allowed_tables": eff.get("tables") or [],
        "allowed_dashboards": eff.get("dashboards") or [],
    }

@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, response: Response, request: Request):
    import logging
    logger = logging.getLogger(__name__)
    
    username = (req.username or "").strip()
    user = get_user_repository().get_user_by_username(username)

    if not user:
        logger.info("Login failed: unknown username %r", username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    if not user.is_active:
        logger.info("Login failed: disabled account %r", username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is disabled. Contact your administrator.",
        )

    if not _login_role_matches(req.role, user.role):
        logger.warning(
            "Login failed: role mismatch for %r — sign-in tile %s but account role is %s",
            username,
            _role_value(req.role),
            _role_value(user.role),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                f"Wrong role selected. This account is '{_role_value(user.role)}'. "
                f"Go back and choose the matching role tile."
            ),
        )

    if not AuthService.verify_password(req.password, user.password_hash):
        logger.info("Login failed: bad password for %r (role=%s)", username, _role_value(user.role))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        sc = _scope_for_token(user)
        from app.services.audit_service import audit_service
        audit_service.log_activity(
            user=user,
            action="LOGIN",
            resource_type="USER",
            resource_id=user.user_id,
            details={"role": user.role.value if hasattr(user.role, 'value') else str(user.role)}
        )
    except Exception:
        sc = {
            "allowed_datasources": ["databricks", "snowflake", "bigquery"] if user.role in (UserRole.ADMIN, UserRole.SUPER_ADMIN) else [],
            "allowed_connections": [],
            "allowed_tables": [],
            "allowed_dashboards": [],
        }

    # 1. Create Session in Firestore (Option B - Sliding Session)
    session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    session_rec = SessionRecord(
        session_id=session_id,
        user_id=user.user_id,
        username=user.username,
        last_activity=now,
        expires_at=expires_at,
        created_at=now,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent")
    )
    get_user_repository().create_session(session_rec)

    # 2. Create JWT mentioning session_id (Option A)
    token = AuthService.create_access_token(data={
        "sub": user.username, 
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "session_id": session_id
    })

    # 3. Set HTTP-only Cookie
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    return TokenResponse(
        access_token=token,
        role=user.role,
        username=user.username,
        allowed_datasources=sc["allowed_datasources"],
        allowed_connections=sc["allowed_connections"],
        allowed_tables=sc["allowed_tables"],
        allowed_dashboards=sc["allowed_dashboards"],
    )

@router.post("/heartbeat")
async def heartbeat(
    response: Response, 
    request: Request, 
    current_user: User = Depends(get_current_user)
):
    """
    Reset the session timer. 
    Called by frontend during user activity to implement sliding sessions.
    """
    # 1. Extract session_id from current token
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:]
    
    if not token:
        raise HTTPException(status_code=401, detail="No active session")
        
    payload = AuthService.decode_token(token)
    session_id = payload.get("session_id") if payload else None
    
    if not session_id:
        raise HTTPException(status_code=401, detail="Invalid session")

    # 2. Issue NEW JWT with fresh 'exp' claim
    # (session activity is updated by get_current_user via BackgroundTasks)
    new_token = AuthService.create_access_token(data={
        "sub": current_user.username, 
        "role": current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
        "session_id": session_id
    })

    # 4. Refresh Cookie
    response.set_cookie(
        key="access_token",
        value=new_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    return {
        "status": "alive",
        "access_token": new_token,
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "username": current_user.username
    }

@router.post("/logout")
async def logout(response: Response, current_user: User = Depends(get_current_user), request: Request = None):
    # Retrieve session_id from token (either header or cookie)
    token = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:]
    else:
        token = request.cookies.get("access_token")

    if token:
        payload = AuthService.decode_token(token)
        if payload and payload.get("session_id"):
            session_id = payload.get("session_id")
            get_user_repository().delete_session(session_id)
            invalidate_session_cache(session_id, current_user.username)
            from app.services.audit_service import audit_service
            audit_service.log_activity(
                user=current_user,
                action="LOGOUT",
                resource_type="USER",
                resource_id=current_user.user_id,
                details="User logged out"
            )

    response.delete_cookie(key="access_token", httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)
    return {"status": "success", "message": "Logged out successfully"}

@router.get("/me")
async def get_me(current_user: User = Depends(get_current_user)):
    try:
        user_data = get_user_repository().get_user_by_username(current_user.username)
        sc = _scope_for_token(user_data)
    except Exception:
        user_data = current_user
        try:
            sc = _scope_for_token(current_user)
        except Exception:
            sc = {
                "allowed_datasources": ["databricks", "snowflake", "bigquery"]
                if user_data.role in (UserRole.ADMIN, UserRole.SUPER_ADMIN)
                else [],
                "allowed_connections": getattr(user_data, "allowed_connections", None) or [],
                "allowed_tables": getattr(user_data, "allowed_tables", None) or [],
                "allowed_dashboards": getattr(user_data, "allowed_dashboards", None) or [],
            }

    assigned = list(getattr(user_data, "assigned_application_ids", None) or [])
    my_apps = []
    for aid in assigned:
        a = get_app_repository().get_app(aid)
        if a:
            my_apps.append({"app_id": a.app_id, "name": a.name})

    return {
        "user_id": user_data.user_id,
        "username": user_data.username,
        "email": user_data.email,
        "role": user_data.role,
        "name": user_data.name,
        "allowed_datasources": sc["allowed_datasources"],
        "allowed_connections": sc["allowed_connections"],
        "allowed_tables": sc["allowed_tables"],
        "allowed_dashboards": sc["allowed_dashboards"],
        "assigned_application_ids": assigned,
        "my_applications": my_apps,
    }
