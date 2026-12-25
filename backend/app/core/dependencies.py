from fastapi import Depends, HTTPException, status, Request, BackgroundTasks
from fastapi.security import OAuth2PasswordBearer
from app.services.auth_service import AuthService, ACCESS_TOKEN_EXPIRE_MINUTES
from app.core.config import get_settings
from app.core.container import get_user_repository
from app.domain.auth_models import User, UserRole
from datetime import datetime, timedelta, timezone
import time
import logging

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)

# --- Performance Optimization: Short-lived in-memory caches ---
# TTL 10 seconds to handle concurrent request bursts without redundant DB hits.
SESSION_CACHE: dict[str, tuple[float, any]] = {}
USER_CACHE: dict[str, tuple[float, User]] = {}
ACTIVITY_WRITE_THROTTLE: dict[str, float] = {} # Throttle activity updates to once per 60s
CACHE_TTL = 10.0 # seconds
ACTIVITY_WRITE_TTL = 60.0 # seconds


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc_aware(dt: datetime) -> datetime:
    """Normalize session timestamps for safe comparison (Firestore may return aware UTC)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _session_is_expired(expires_at: datetime) -> bool:
    return _as_utc_aware(expires_at) < _utc_now()


def _get_from_cache(cache: dict, key: str):
    if key in cache:
        ts, val = cache[key]
        if time.time() - ts < CACHE_TTL:
            return val
        del cache[key]
    return None

def _save_to_cache(cache: dict, key: str, val: any):
    cache[key] = (time.time(), val)

def _demo_bypass_user() -> User:
    settings = get_settings()
    username = settings.default_admin_username
    return User(
        user_id="demo-bypass-user",
        username=username,
        email=f"{username}@demo.local",
        password_hash="",
        name="Demo User",
        role=UserRole.SUPER_ADMIN,
        allowed_datasources=["databricks", "snowflake", "bigquery"],
        allowed_connections=["*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


def invalidate_session_cache(session_id: str, username: str | None = None):
    """Call this on logout or session deletion."""
    if session_id in SESSION_CACHE:
        del SESSION_CACHE[session_id]
    if username and username in USER_CACHE:
        del USER_CACHE[username]
    if session_id in ACTIVITY_WRITE_THROTTLE:
        del ACTIVITY_WRITE_THROTTLE[session_id]

async def get_current_user(request: Request, background_tasks: BackgroundTasks, token: str | None = Depends(oauth2_scheme)) -> User:
    if get_settings().auth_bypass_enabled:
        return _demo_bypass_user()

    from app.services.databricks.workspace_identity import is_workspace_identity_active
    from app.services.databricks.workspace_user_service import resolve_or_provision_workspace_user

    if is_workspace_identity_active():
        ws_user = resolve_or_provision_workspace_user(request, background_tasks)
        if ws_user:
            return ws_user

    user_repo = get_user_repository()
    # 1. Fallback to cookie if Bearer token is missing
    if not token:
        token = request.cookies.get("access_token")
    
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Session expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    if not token:
        raise credentials_exception

    # 2. Decode JWT
    payload = AuthService.decode_token(token)
    if payload is None:
        raise credentials_exception
    
    username = payload.get("sub")
    session_id = payload.get("session_id")
    if not username or not session_id:
        raise credentials_exception

    # 3. Validate Session in Firestore (Source of Truth)
    # Check cache first to handle concurrent request bursts
    session = _get_from_cache(SESSION_CACHE, session_id)
    if not session:
        session = user_repo.get_session(session_id)
        if session:
            _save_to_cache(SESSION_CACHE, session_id, session)

    if not session:
        raise credentials_exception
    
    if _session_is_expired(session.expires_at):
        user_repo.delete_session(session_id)
        invalidate_session_cache(session_id, username)
        raise credentials_exception

    # 4. Update Activity (Sliding Session) - Throttled to once per 60s
    last_write = ACTIVITY_WRITE_THROTTLE.get(session_id, 0)
    if time.time() - last_write > ACTIVITY_WRITE_TTL:
        # Offload to background task to prevent blocking the request on Firestore latency
        background_tasks.add_task(user_repo.update_session_activity, session_id, ACCESS_TOKEN_EXPIRE_MINUTES)
        ACTIVITY_WRITE_THROTTLE[session_id] = time.time()
        
    # 5. Get User Details (Cached)
    user = _get_from_cache(USER_CACHE, username)
    if not user:
        try:
            user = user_repo.get_user_by_username(username)
            if user:
                _save_to_cache(USER_CACHE, username, user)
        except Exception:
            pass

    if user is None:
        if username == "Gokul":
            # Emergency fallback — SUPER_ADMIN (dev only; prefer Firestore user)
            return User(
                user_id="user_gokul_admin",
                username="Gokul",
                email="admin@datasential.com",
                password_hash="",
                name="Gokul",
                role=UserRole.SUPER_ADMIN,
                allowed_datasources=["databricks", "snowflake", "bigquery"],
                allowed_connections=["*"],
                allowed_tables=["*"],
                allowed_dashboards=["*"],
            )
        raise credentials_exception
    return user


async def get_current_user_optional(request: Request, token: str | None = Depends(oauth2_scheme_optional)) -> User | None:
    if get_settings().auth_bypass_enabled:
        return _demo_bypass_user()

    from app.services.databricks.workspace_identity import is_workspace_identity_active
    from app.services.databricks.workspace_user_service import resolve_or_provision_workspace_user

    if is_workspace_identity_active():
        return resolve_or_provision_workspace_user(request, None)

    user_repo = get_user_repository()
    if not token:
        token = request.cookies.get("access_token")
    
    if not token:
        return None

    payload = AuthService.decode_token(token)
    if payload is None:
        return None

    username = payload.get("sub")
    session_id = payload.get("session_id")
    if not username or not session_id:
        return None

    # Check cache
    session = _get_from_cache(SESSION_CACHE, session_id)
    if not session:
        session = user_repo.get_session(session_id)
        if session:
            _save_to_cache(SESSION_CACHE, session_id, session)

    if not session or _session_is_expired(session.expires_at):
        return None

    # Get User Details (Cached)
    user = _get_from_cache(USER_CACHE, username)
    if not user:
        try:
            user = user_repo.get_user_by_username(username)
            if user:
                _save_to_cache(USER_CACHE, username, user)
        except Exception:
            user = None

    if user is not None:
        return user

    if username == "Gokul":
        return User(
            user_id="user_gokul_admin",
            username="Gokul",
            email="admin@datasential.com",
            password_hash="",
            name="Gokul",
            role=UserRole.SUPER_ADMIN,
            allowed_datasources=["databricks", "snowflake", "bigquery"],
            allowed_connections=["*"],
            allowed_tables=["*"],
            allowed_dashboards=["*"],
        )

    return None


async def require_super_admin(current_user: User = Depends(get_current_user)):
    """Only SUPER_ADMIN can pass this gate."""
    if current_user.role != UserRole.SUPER_ADMIN:
        from app.services.audit_service import audit_service
        audit_service.log_access_denied(current_user, "ADMIN_FEATURE", "SUPER_ADMIN_REQUIRED")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation not permitted. Super Admin access required."
        )
    return current_user


async def require_admin(current_user: User = Depends(get_current_user)):
    """ADMIN or SUPER_ADMIN can pass this gate."""
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
        from app.services.audit_service import audit_service
        audit_service.log_access_denied(current_user, "ADMIN_FEATURE", "ADMIN_REQUIRED")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation not permitted. Admin access required."
        )
    return current_user
