from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import AuthSession, LoginAttempt, User
from ..schemas import Token, UserCreate, UserOut
from ..security import (
    ROLES, create_token, current_user, hash_password, hash_refresh, new_device_id,
    new_refresh_token, require, sign_device_id, verify_device_cookie, verify_password,
)
from ..services import ratelimit
from ..services.audit import record

router = APIRouter(prefix="/api/auth", tags=["auth"])

REFRESH_COOKIE = "gop_refresh"
DEVICE_COOKIE = "gop_device"


def _client_ip(request: Request) -> str:
    # request.client.host is the trusted peer. X-Forwarded-For is spoofable, so
    # it is NOT trusted for rate-limiting; behind a real proxy configure the
    # proxy to set the peer or use ProxyHeadersMiddleware.
    return request.client.host if request.client else ""


def _ua(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:400]


def _log_attempt(db: Session, email: str, request: Request, success: bool, reason: str = "") -> None:
    db.add(LoginAttempt(email=email[:255], ip=_client_ip(request), user_agent=_ua(request),
                        success=success, reason=reason[:80]))
    db.commit()


def _issue_session(db: Session, user: User, request: Request, response: Response) -> str:
    """Create a rotating refresh session, set httponly cookies, return access token."""
    device_id = verify_device_cookie(request.cookies.get(DEVICE_COOKIE)) or new_device_id()
    raw_refresh, refresh_hash = new_refresh_token()
    now = datetime.now(timezone.utc)
    db.add(AuthSession(
        user_id=user.id, refresh_hash=refresh_hash, device_id=device_id,
        ip=_client_ip(request), user_agent=_ua(request),
        issued_at=now, last_used_at=now,
        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    db.commit()

    secure = settings.is_production
    response.set_cookie(REFRESH_COOKIE, raw_refresh, httponly=True, samesite="strict",
                        secure=secure, path="/api/auth",
                        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400)
    response.set_cookie(DEVICE_COOKIE, sign_device_id(device_id), httponly=True, samesite="lax",
                        secure=secure, path="/", max_age=365 * 86400)
    return create_token(user.email, user.role)


@router.post("/login", response_model=Token)
def login(request: Request, response: Response,
          form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email = form.username.lower().strip()
    ip = _client_ip(request)

    # rate limit brute force by IP + email
    allowed, retry = ratelimit.check(f"login:{ip}:{email}", settings.LOGIN_RATE_MAX,
                                     settings.LOGIN_RATE_WINDOW_SECONDS)
    if not allowed:
        _log_attempt(db, email, request, False, "rate_limited")
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.",
                            headers={"Retry-After": str(retry)})

    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(form.password, user.password_hash) or not user.is_active:
        _log_attempt(db, email, request, False, "bad_credentials")
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    ratelimit.reset(f"login:{ip}:{email}")
    _log_attempt(db, email, request, True, "ok")
    access = _issue_session(db, user, request, response)
    record(db, user, "LOGIN", "user", user.id, {"ip": ip})
    return Token(access_token=access, role=user.role, email=user.email, full_name=user.full_name)


@router.post("/refresh", response_model=Token)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(status_code=401, detail="No refresh session")

    sess = db.execute(
        select(AuthSession).where(AuthSession.refresh_hash == hash_refresh(raw))
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)

    def _expiry_aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    if (not sess or sess.revoked
            or _expiry_aware(sess.expires_at) < now
            or _expiry_aware(sess.last_used_at) < now - timedelta(minutes=settings.IDLE_TIMEOUT_MINUTES)):
        if sess:
            sess.revoked = True
            db.commit()
        response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
        raise HTTPException(status_code=401, detail="Session expired — please sign in again.")

    user = db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Account unavailable")

    # rotate: revoke old, issue new (refresh-token rotation defends against replay)
    sess.revoked = True
    db.commit()
    access = _issue_session(db, user, request, response)
    return Token(access_token=access, role=user.role, email=user.email, full_name=user.full_name)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        sess = db.execute(
            select(AuthSession).where(AuthSession.refresh_hash == hash_refresh(raw))
        ).scalar_one_or_none()
        if sess and not sess.revoked:
            sess.revoked = True
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.get("/login-history")
def login_history(limit: int = 100, db: Session = Depends(get_db), _: User = Depends(require("admin"))):
    """Recent login attempts + active sessions — failed-login monitoring."""
    limit = max(1, min(limit, 500))
    attempts = db.execute(
        select(LoginAttempt).order_by(LoginAttempt.created_at.desc()).limit(limit)
    ).scalars().all()
    now = datetime.now(timezone.utc)
    sessions = db.execute(
        select(AuthSession).where(AuthSession.revoked.is_(False)).order_by(AuthSession.last_used_at.desc()).limit(100)
    ).scalars().all()
    return {
        "attempts": [
            {"email": a.email, "ip": a.ip, "success": a.success, "reason": a.reason,
             "user_agent": a.user_agent, "at": a.created_at}
            for a in attempts
        ],
        "active_sessions": [
            {"user_id": s.user_id, "ip": s.ip, "device_id": s.device_id[:8],
             "last_used_at": s.last_used_at, "expires_at": s.expires_at}
            for s in sessions if (s.expires_at if s.expires_at.tzinfo else s.expires_at.replace(tzinfo=timezone.utc)) > now
        ],
    }


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require("admin"))):
    return db.query(User).order_by(User.id).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), actor: User = Depends(require("admin"))):
    if body.role not in ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {ROLES}")
    email = body.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="A user with that email already exists")
    u = User(
        email=email, full_name=body.full_name, role=body.role, site_id=body.site_id,
        password_hash=hash_password(body.password),
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    record(db, actor, "USER_CREATE", "user", u.id, {"email": u.email, "role": u.role})
    return u
