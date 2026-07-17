import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import bcrypt
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import User

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# bcrypt operates on at most 72 bytes; longer input must be truncated explicitly
# or the library raises. We hash the UTF-8 bytes and cap them.
_MAX_PW_BYTES = 72

ROLES = ("admin", "manager", "viewer")
RANK = {"viewer": 0, "manager": 1, "admin": 2}


def _pw_bytes(p: str) -> bytes:
    return p.encode("utf-8")[:_MAX_PW_BYTES]


def hash_password(p: str) -> str:
    return bcrypt.hashpw(_pw_bytes(p), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_pw_bytes(plain), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_token(sub: str, role: str) -> str:
    """Short-lived access token (JWT)."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub, "role": role, "type": "access",
        "iat": now, "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


# ---- refresh tokens (opaque, stored only as a hash) ----
def new_refresh_token() -> tuple[str, str]:
    """Return (raw_token, sha256_hash). Only the hash is persisted."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh(raw)


def hash_refresh(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---- signed device id cookie (basic device/session tracking) ----
def sign_device_id(device_id: str) -> str:
    sig = hmac.new(settings.SECRET_KEY.encode(), device_id.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{device_id}.{sig}"


def verify_device_cookie(value: str | None) -> str | None:
    """Return the device_id if the cookie signature is valid, else None."""
    if not value or "." not in value:
        return None
    device_id, _, sig = value.rpartition(".")
    expected = hmac.new(settings.SECRET_KEY.encode(), device_id.encode(), hashlib.sha256).hexdigest()[:32]
    return device_id if hmac.compare_digest(sig, expected) else None


def new_device_id() -> str:
    return secrets.token_hex(16)


def current_user(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> User:
    cred_err = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        email = payload.get("sub")
        if not email or payload.get("type") not in ("access", None):
            raise cred_err
    except JWTError:
        raise cred_err

    user = db.query(User).filter(User.email == email).first()
    if not user or not user.is_active:
        raise cred_err
    return user


def require(min_role: str):
    """Dependency factory: require at least `min_role`."""
    def guard(user: User = Depends(current_user)) -> User:
        if RANK.get(user.role, -1) < RANK[min_role]:
            raise HTTPException(status_code=403, detail=f"Requires {min_role} role or higher")
        return user
    return guard


def can_write_site(user: User, site_id: int) -> bool:
    """Admins write anywhere; managers only their assigned site (or all if unscoped)."""
    if user.role == "admin":
        return True
    if user.role == "manager":
        return user.site_id is None or user.site_id == site_id
    return False
