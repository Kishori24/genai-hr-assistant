import hashlib
import logging
import math
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone

from app.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.auth import dependencies as access
from app.auth import hash_password, verify_password
from app.auth.dependencies import get_current_user_id
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User, UserRole
from app.schemas.user import (
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    UserCreate,
    UserLogin,
    UserResponse,
)
from app.services.email_service import (
    build_password_reset_url,
    is_email_configured,
    send_password_reset_email,
)
from config import settings
from database import get_db
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
logger = logging.getLogger(__name__)

RESET_PURPOSE = "password_reset"
GENERIC_FORGOT_PASSWORD_MESSAGE = (
    "If an account with that email exists, a password reset link has been sent."
)
INVALID_RESET_LINK_MESSAGE = "Invalid or expired password reset link"
RESET_WINDOW_SECONDS = 900.0
RESET_MAX_TRACKED_KEYS = 10_000


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_reset_token() -> str:
    return secrets.token_urlsafe(32)


def hash_reset_token(raw_token: str) -> str:
    digest_input = f"orgix:{RESET_PURPOSE}:v1:{raw_token}".encode("utf-8")
    return hashlib.sha256(digest_input).hexdigest()


class SlidingWindowLimiter:
    """Single-process, bounded sliding-window rate limiter.

    State lives in process memory only and is not shared across workers/replicas.
    """

    def __init__(
        self,
        max_requests: int,
        window_seconds: float = RESET_WINDOW_SECONDS,
        max_tracked_keys: int = RESET_MAX_TRACKED_KEYS,
        cleanup_interval_seconds: float = 60.0,
    ):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_tracked_keys = max_tracked_keys
        self.cleanup_interval_seconds = cleanup_interval_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._last_cleanup = time.monotonic()

    def _cleanup(self, now: float, force: bool = False) -> None:
        if not force and (now - self._last_cleanup) < self.cleanup_interval_seconds:
            return
        cutoff = now - self.window_seconds
        stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for key in stale:
            self._buckets.pop(key, None)
        self._last_cleanup = now

    def check(self, key: str, detail: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            self._cleanup(now, force=len(self._buckets) >= self.max_tracked_keys)
            bucket = self._buckets.get(key)
            if bucket is None:
                if len(self._buckets) >= self.max_tracked_keys:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Password reset service is busy. Please try again later.",
                        headers={"Retry-After": "60"},
                    )
                bucket = deque()
                self._buckets[key] = bucket
            else:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (now - bucket[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=detail,
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._last_cleanup = time.monotonic()


forgot_ip_limiter = SlidingWindowLimiter(max_requests=20)
forgot_email_limiter = SlidingWindowLimiter(max_requests=3)
reset_ip_limiter = SlidingWindowLimiter(max_requests=20)


def _client_ip_key(request: Request) -> str:
    host = request.client.host if request.client and request.client.host else "unknown"
    return hashlib.sha256(f"ip:{host}".encode("utf-8")).hexdigest()


def _email_key(email: str) -> str:
    return hashlib.sha256(f"email:{email}".encode("utf-8")).hexdigest()


def _deliver_reset_email(to_email: str, reset_url: str, expires_minutes: int) -> None:
    try:
        send_password_reset_email(to_email, reset_url, expires_minutes)
    except Exception as exc:
        logger.error("Password reset email delivery failed (%s)", type(exc).__name__)


@router.get("/me")
def identity(uid=Depends(get_current_user_id), db=Depends(get_db)):
    user = db.get(User, uuid.UUID(uid))
    return {
        "user_id": user.id,
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "updated_at": user.updated_at,
    }


def redeem(db, user, token):
    from app.routes.organizations import accept_invitation
    from app.schemas.organization import InvitationTokenRequest

    if not token or len(token.strip()) < 16:
        raise HTTPException(403, "Use a valid organization invitation to join Veymant.")
    accept_invitation(InvitationTokenRequest(token=token), db, str(user.id))


@router.post(
    "/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED
)
async def register(user_data: UserCreate, db: Session = Depends(get_db)):
    """Register a new user"""
    if access.internal_only() and not user_data.invitation:
        raise HTTPException(403, "Registration requires an organization invitation.")
    # Check if user exists
    existing_user = db.query(User).filter(User.email == user_data.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    # Create new user
    new_user = User(
        email=user_data.email,
        full_name=user_data.full_name,
        password_hash=hash_password(user_data.password),
        # Account role is assigned by the server; public registration cannot
        # elevate itself to an HR or admin account.
        role=UserRole.HR if access.internal_only() else UserRole.CANDIDATE,
        is_active=True,
        is_verified=False,
    )

    db.add(new_user)
    try:
        if access.internal_only():
            db.info["registering"] = True
            db.flush()
            if user_data.organization_name:
                from app.routes.organizations import create_organization
                from app.schemas.organization import OrganizationCreate

                name = user_data.organization_name.strip()
                digest = hashlib.sha256(
                    f"{new_user.email}\n{name}\n{user_data.invitation}".encode()
                ).hexdigest()
                if (
                    len(name) < 2
                    or len(user_data.invitation) < 32
                    or time.time() >= settings.ORG_SETUP_EXPIRES
                    or not secrets.compare_digest(settings.ORG_SETUP_DIGEST, digest)
                ):
                    raise HTTPException(
                        403, "Organization setup authorization invalid or expired."
                    )
                create_organization(OrganizationCreate(name=name), db, str(new_user.id))
            else:
                redeem(db, new_user, user_data.invitation)
        else:
            db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    db.refresh(new_user)

    logger.info("New user registered: %s", new_user.id)
    return new_user


@router.post("/login")
async def login(credentials: UserLogin, db: Session = Depends(get_db)):
    """Login user and return access token"""
    user = db.query(User).filter(User.email == credentials.email).first()

    if not user or not verify_password(credentials.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    joined = False
    if access.internal_only() and not access.has_workspace(db, user):
        joined = True
        redeem(db, user, credentials.invitation)
    access.require_workspace(db, user)
    user.last_login = datetime.utcnow()
    db.commit()

    # Create tokens
    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "email": user.email,
            "role": user.role,
            "ver": user.token_version,
        }
    )
    refresh_token = create_refresh_token(user.id, user.token_version)

    logger.info("User logged in: %s", user.id)

    return {
        "joined": joined,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.JWT_EXPIRATION_HOURS * 3600,
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
        },
    }


@router.post("/refresh")
async def refresh_token(body: dict, db: Session = Depends(get_db)):
    """Refresh access token using refresh token"""
    refresh_token_str = body.get("refresh_token")

    if not refresh_token_str:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Refresh token required",
        )

    payload = decode_token(refresh_token_str)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    try:
        user_id = uuid.UUID(payload.get("sub", ""))
    except (ValueError, TypeError):
        user_id = None
    user = db.query(User).filter(User.id == user_id).first() if user_id else None

    if not user or not user.is_active or payload.get("ver", 0) != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    access.require_workspace(db, user)
    # Create new access token
    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "email": user.email,
            "role": user.role,
            "ver": user.token_version,
        }
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.JWT_EXPIRATION_HOURS * 3600,
    }


@router.post("/logout")
async def logout(
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Revoke all tokens issued to the current user."""
    user = db.query(User).filter(User.id == uuid.UUID(current_user_id)).first()
    if user:
        user.token_version += 1
        db.commit()
    return {"message": "Logged out successfully"}


@router.post("/change-password")
async def change_password(
    password_data: PasswordChange,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Change user password"""
    user = db.query(User).filter(User.id == uuid.UUID(current_user_id)).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    user_id = user.id
    expected_token_version = user.token_version
    current_password_hash = user.password_hash

    # End read transaction before CPU-bound bcrypt work.
    db.rollback()

    # Verify old password
    if not verify_password(password_data.old_password, current_password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid current password",
        )

    # Atomically update password and invalidate existing sessions only if state is unchanged.
    new_password_hash = hash_password(password_data.new_password)
    now = _utcnow_naive()
    updated_user = db.execute(
        update(User)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            User.token_version == expected_token_version,
            User.password_hash == current_password_hash,
        )
        .values(
            password_hash=new_password_hash,
            token_version=User.token_version + 1,
            updated_at=now,
        )
    )
    if updated_user.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired or been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Invalidate unused reset links in the same transaction.
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.commit()

    logger.info("Password changed for user: %s", user_id)

    return {"message": "Password changed successfully"}


@router.post("/forgot-password")
def forgot_password(
    body: PasswordResetRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Request a single-use expiring password reset email without account enumeration."""
    forgot_ip_limiter.check(
        _client_ip_key(request),
        "Too many password reset requests. Please try again later.",
    )
    forgot_email_limiter.check(
        _email_key(body.email),
        "Too many password reset requests. Please try again later.",
    )

    if not is_email_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email is not configured on this server. Please contact an administrator.",
        )

    user = db.query(User).filter(User.email == body.email).first()
    if user and user.is_active:
        now = _utcnow_naive()
        expires_minutes = settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
        raw_token = generate_reset_token()
        token_hash = hash_reset_token(raw_token)

        # Invalidate any previously issued unused reset tokens for this account.
        db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=token_hash,
                purpose=RESET_PURPOSE,
                token_version=user.token_version,
                expires_at=now + timedelta(minutes=expires_minutes),
            )
        )
        db.commit()

        reset_url = build_password_reset_url(raw_token)
        background_tasks.add_task(
            _deliver_reset_email, user.email, reset_url, expires_minutes
        )

    return {"message": GENERIC_FORGOT_PASSWORD_MESSAGE}


@router.post("/reset-password")
def reset_password(
    body: PasswordResetConfirm,
    request: Request,
    db: Session = Depends(get_db),
):
    """Consume a single-use password reset token atomically and revoke existing JWTs."""
    reset_ip_limiter.check(
        _client_ip_key(request),
        "Too many password reset attempts. Please try again later.",
    )

    now = _utcnow_naive()
    token_hash = hash_reset_token(body.token)

    # Read-only pre-check to reject invalid/expired tokens without incurring bcrypt work.
    token_row = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_hash)
        .first()
    )
    if (
        not token_row
        or token_row.purpose != RESET_PURPOSE
        or token_row.used_at is not None
        or token_row.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_LINK_MESSAGE,
        )

    user = db.query(User).filter(User.id == token_row.user_id).first()
    if not user or not user.is_active or user.token_version != token_row.token_version:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_LINK_MESSAGE,
        )

    token_id = token_row.id
    user_id = user.id
    expected_token_version = token_row.token_version

    # End read transaction before CPU-bound bcrypt hashing.
    db.rollback()

    new_password_hash = hash_password(body.new_password)
    consume_at = _utcnow_naive()

    # Atomically claim the single-use token.
    claim = db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.id == token_id,
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.purpose == RESET_PURPOSE,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > consume_at,
        )
        .values(used_at=consume_at)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_LINK_MESSAGE,
        )

    # Atomically update password and bump token_version only if unchanged since issuance.
    updated_user = db.execute(
        update(User)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            User.token_version == expected_token_version,
        )
        .values(
            password_hash=new_password_hash,
            token_version=User.token_version + 1,
            updated_at=consume_at,
        )
    )
    if updated_user.rowcount != 1:
        # Commit burning the stale token so it cannot be retried.
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_LINK_MESSAGE,
        )

    # Invalidate any other unused reset tokens for this account.
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=consume_at)
    )
    db.commit()

    logger.info("Password reset completed for user: %s", user_id)

    return {
        "message": "Password reset successfully. Please sign in with your new password."
    }
