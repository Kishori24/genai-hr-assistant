import uuid

from app.auth.jwt import decode_token
from app.models.user import User
from database import get_db
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session


def internal_only():
    return True


def has_workspace(db, user):
    from app.models.organization import Organization
    from app.models.organization import OrganizationMembership as M

    return (
        db.query(M.id)
        .join(Organization, Organization.id == M.organization_id)
        .filter(
            M.user_id == user.id, M.status == "active", Organization.is_active.is_(True)
        )
        .first()
        is not None
    )


def require_workspace(db, user):
    if internal_only() and not has_workspace(db, user):
        raise HTTPException(
            403,
            "Active organization membership required. Open an invitation from your administrator.",
        )


def get_current_user_id(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(authorization.split(" ", 1)[1])
    if not payload or payload.get("type", "access") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active or payload.get("ver", 0) != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired or been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    require_workspace(db, user)
    return str(user.id)
