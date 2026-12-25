import os
import logging
import bcrypt
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Secret key to sign JWT tokens (In production, this should be in Secret Manager)
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "datasential-super-secret-key-123")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes
COOKIE_SECURE = settings.session_cookie_secure
COOKIE_SAMESITE = "lax"


def _safe_password(password: str) -> bytes:
    """Truncate password to 72 bytes and return as bytes (bcrypt limit)."""
    if not password:
        return b""
    return password.encode("utf-8")[:72]

class AuthService:
    @staticmethod
    def hash_password(password: str) -> str:
        try:
            salt = bcrypt.gensalt(rounds=12)
            # Ensure password is bytes
            pw_bytes = _safe_password(password)
            hashed = bcrypt.hashpw(pw_bytes, salt)
            return hashed.decode("utf-8")
        except Exception as e:
            logger.error(f"Hashing failed: {e}")
            raise

    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        if not plain_password or not hashed_password:
            return False
        try:
            pw_bytes = _safe_password(plain_password)
            h_bytes = hashed_password.encode("utf-8")
            return bcrypt.checkpw(pw_bytes, h_bytes)
        except Exception as e:
            logger.warning(f"Password verification failed: {e}")
            return False

    @staticmethod
    def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_jwt

    @staticmethod
    def decode_token(token: str) -> Optional[dict]:
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            return payload
        except JWTError:
            return None
