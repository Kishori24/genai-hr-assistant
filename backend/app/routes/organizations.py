import hashlib
import logging
import re
import secrets
import uuid
from datetime import timedelta
from typing import Optional

from app.auth.dependencies import get_current_user_id
from app.models.attendance import TimeEntry
from app.models.leave import LeaveRequest
from app.models.meeting import cancel_future_meetings_for_employee
from app.models.organization import (
    AIActionPlan,
    AIActionStatus,
    AuditLog,
    Employee,
    EmployeeStatus,
    InvitationStatus,
    MembershipStatus,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    OrgRole,
    utcnow_naive,
)
from app.models.reporting import clear_reporting
from app.models.shift import cancel_future_shifts
from app.models.user import User
from app.schemas.organization import (
    AIActionConfirmRequest,
    AIActionConfirmResponse,
    AIActionPlanRequest,
    AIActionPlanResponse,
    AuditLogResponse,
    EmployeeDirectoryResponse,
    EmployeeResponse,
    EmployeeUpdate,
    InvitationPreviewResponse,
    InvitationResponse,
    InvitationTokenRequest,
    MembershipResponse,
    MembershipRoleUpdate,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationSummaryResponse,
    OrganizationUpdate,
)
from app.services.orgix_ai_actions import (
    SUPPORTED_ACTION_TYPE,
    parse_invite_instruction,
)
from config import settings
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

org_router = APIRouter(prefix="/api/v1/organizations", tags=["Organizations"])
invite_router = APIRouter(prefix="/api/v1/invitations", tags=["Invitations"])
logger = logging.getLogger(__name__)

INVITE_TOKEN_PURPOSE = "org_invite"
INVITE_EXPIRE_HOURS = 72
AI_PLAN_EXPIRE_MINUTES = 60

ROLE_RANK: dict[str, int] = {
    OrgRole.EMPLOYEE.value: 1,
    OrgRole.HR.value: 2,
    OrgRole.ADMIN.value: 3,
    OrgRole.OWNER.value: 4,
}

# Explicit invite authority matrix: prevents privilege escalation.
ALLOWED_INVITE_ROLES: dict[str, set[str]] = {
    OrgRole.OWNER.value: {
        OrgRole.ADMIN.value,
        OrgRole.HR.value,
        OrgRole.EMPLOYEE.value,
    },
    OrgRole.ADMIN.value: {OrgRole.HR.value, OrgRole.EMPLOYEE.value},
    OrgRole.HR.value: {OrgRole.EMPLOYEE.value},
    OrgRole.EMPLOYEE.value: set(),
}

ADMIN_ROLES = {OrgRole.OWNER.value, OrgRole.ADMIN.value}
STAFF_ROLES = {OrgRole.OWNER.value, OrgRole.ADMIN.value, OrgRole.HR.value}


def _parse_uuid(value: str, detail: str = "Resource not found") -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _generate_invite_token() -> str:
    return secrets.token_urlsafe(32)


def hash_invite_token(raw_token: str) -> str:
    digest_input = f"orgix:{INVITE_TOKEN_PURPOSE}:v1:{raw_token.strip()}".encode(
        "utf-8"
    )
    return hashlib.sha256(digest_input).hexdigest()


def build_invite_url(raw_token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/#accept-invite={raw_token}"


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:56]
    if not base:
        base = "organization"
    return f"{base}-{secrets.token_hex(3)}"


_SENSITIVE_AUDIT_KEYS = (
    "token",
    "secret",
    "password",
    "invite_code",
    "invite_url",
    "api_key",
    "authorization",
    "cookie",
)


def _sanitize_audit_value(val):
    if isinstance(val, dict):
        return {
            str(k): _sanitize_audit_value(v)
            for k, v in val.items()
            if not any(bad in str(k).lower() for bad in _SENSITIVE_AUDIT_KEYS)
        }
    if isinstance(val, list):
        return [_sanitize_audit_value(item) for item in val]
    return val


def _record_audit(
    db: Session,
    organization_id: uuid.UUID,
    actor_user_id: Optional[uuid.UUID],
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> AuditLog:
    # Defense in depth: recursively strip token/secret-like keys from audit metadata.
    safe_meta = _sanitize_audit_value(metadata) if isinstance(metadata, dict) else {}
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        metadata_json=safe_meta,
    )
    db.add(entry)
    return entry


def _is_postgres(db: Session) -> bool:
    return db.bind is not None and db.bind.dialect.name == "postgresql"


def _lock_organization(db: Session, org_id: uuid.UUID) -> Optional[Organization]:
    """Serialize tenant mutations on PostgreSQL via SELECT ... FOR UPDATE.

    Always uses ``populate_existing()`` so callers never observe stale ORM state
    cached before acquiring the lock.
    """
    q = db.query(Organization).filter(Organization.id == org_id).populate_existing()
    if _is_postgres(db):
        q = q.with_for_update()
    return q.first()


def _lock_user(db: Session, user_id: uuid.UUID) -> Optional[User]:
    """Serialize user deletion and membership creation on PostgreSQL.

    Acquires ``SELECT ... FOR NO KEY UPDATE`` (via SQLAlchemy's
    ``key_share=True``) with ``populate_existing()`` so concurrent account
    deletion, organization creation, and invitation acceptance for the same
    user strictly serialize (global lock order: ``user -> sorted orgs``)
    without blocking ``FOR KEY SHARE`` foreign-key checks from org-scoped
    writes such as audit log inserts.
    """
    q = db.query(User).filter(User.id == user_id).populate_existing()
    if _is_postgres(db):
        q = q.with_for_update(key_share=True)
    return q.first()


def _get_org_and_membership(
    db: Session,
    org_id: str,
    user_id: str,
    allowed_roles: Optional[set[str]] = None,
    lock_org: bool = False,
) -> tuple[Organization, OrganizationMembership]:
    """Resolve active tenant membership server-side.

    Returns 404 for non-members (avoiding tenant existence leaks) and
    403 for active members lacking the required role.
    """
    org_uuid = _parse_uuid(org_id, "Organization not found")
    user_uuid = _parse_uuid(user_id, "Authentication required")

    if lock_org:
        org = _lock_organization(db, org_uuid)
        if not org or not org.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found"
            )
    else:
        org = (
            db.query(Organization)
            .filter(Organization.id == org_uuid, Organization.is_active.is_(True))
            .first()
        )
        if not org:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found"
            )

    membership_q = db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == org.id,
        OrganizationMembership.user_id == user_uuid,
        OrganizationMembership.status == MembershipStatus.ACTIVE.value,
    )
    if lock_org:
        membership_q = membership_q.populate_existing()
    membership = membership_q.first()
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found"
        )

    if allowed_roles is not None and membership.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action in this organization.",
        )

    return org, membership


def _assert_can_invite_role(actor_role: str, target_role: str) -> None:
    allowed = ALLOWED_INVITE_ROLES.get(actor_role, set())
    if target_role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your role ({actor_role}) cannot invite users as {target_role}.",
        )


def _count_active_owners(db: Session, org_id: uuid.UUID) -> int:
    return (
        db.query(func.count(OrganizationMembership.id))
        .filter(
            OrganizationMembership.organization_id == org_id,
            OrganizationMembership.role == OrgRole.OWNER.value,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .scalar()
        or 0
    )


def _serialize_org(
    db: Session, org: Organization, membership: OrganizationMembership
) -> OrganizationResponse:
    employee_count = (
        db.query(func.count(Employee.id))
        .filter(
            Employee.organization_id == org.id,
            Employee.status != EmployeeStatus.INACTIVE.value,
        )
        .scalar()
        or 0
    )
    member_count = (
        db.query(func.count(OrganizationMembership.id))
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .scalar()
        or 0
    )
    return OrganizationResponse(
        id=org.id,
        name=org.name,
        slug=org.slug,
        industry=org.industry,
        description=org.description,
        is_active=org.is_active,
        role=membership.role,  # type: ignore[arg-type]
        membership_id=membership.id,
        employee_count=employee_count,
        member_count=member_count,
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


def _serialize_invitation(inv: OrganizationInvitation) -> InvitationResponse:
    now = utcnow_naive()
    display_status = inv.status
    if display_status == InvitationStatus.PENDING.value and inv.expires_at <= now:
        display_status = InvitationStatus.EXPIRED.value
    return InvitationResponse(
        id=inv.id,
        organization_id=inv.organization_id,
        email=inv.email,
        full_name=inv.full_name,
        role=inv.role,  # type: ignore[arg-type]
        department=inv.department,
        job_title=inv.job_title,
        status=display_status,
        expires_at=inv.expires_at,
        accepted_at=inv.accepted_at,
        revoked_at=inv.revoked_at,
        created_at=inv.created_at,
    )


def _serialize_plan(plan: AIActionPlan) -> AIActionPlanResponse:
    now = utcnow_naive()
    display_status = plan.status
    if (
        display_status
        in {
            AIActionStatus.PENDING_CONFIRMATION.value,
            AIActionStatus.NEEDS_CLARIFICATION.value,
        }
        and plan.expires_at <= now
    ):
        display_status = AIActionStatus.EXPIRED.value
    return AIActionPlanResponse(
        id=plan.id,
        organization_id=plan.organization_id,
        action_type=plan.action_type,
        raw_instruction=plan.raw_instruction,
        status=display_status,
        parsed_params=plan.parsed_params or {},
        missing_fields=plan.missing_fields or [],
        clarification_message=plan.clarification_message,
        summary=plan.summary,
        expires_at=plan.expires_at,
        confirmed_at=plan.confirmed_at,
        cancelled_at=plan.cancelled_at,
        executed_at=plan.executed_at,
        result_summary=plan.result_summary or {},
        created_at=plan.created_at,
    )


# ---------------------------------------------------------------------------
# Organization CRUD & Switching
# ---------------------------------------------------------------------------


@org_router.post(
    "", response_model=OrganizationResponse, status_code=status.HTTP_201_CREATED
)
def create_organization(
    body: OrganizationCreate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Create a new organization; the authenticated creator becomes active owner."""
    if not body.name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Organization name is required",
        )

    user_uuid = _parse_uuid(current_user_id, "Authentication required")
    # Lock the user row first so org creation strictly serializes against account deletion.
    user = _lock_user(db, user_uuid)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    now = utcnow_naive()
    org = Organization(
        name=body.name,
        slug=_slugify(body.name),
        industry=body.industry,
        description=body.description,
        created_by_user_id=user.id,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(org)
            db.flush()
    except IntegrityError:
        org.slug = _slugify(body.name)
        db.add(org)
        db.flush()

    membership = OrganizationMembership(
        organization_id=org.id,
        user_id=user.id,
        role=OrgRole.OWNER.value,
        status=MembershipStatus.ACTIVE.value,
        created_at=now,
        updated_at=now,
    )
    db.add(membership)
    db.flush()

    owner_employee = Employee(
        organization_id=org.id,
        user_id=user.id,
        membership_id=membership.id,
        full_name=user.full_name,
        email=user.email.strip().lower(),
        job_title="Founder / Owner",
        status=EmployeeStatus.ACTIVE.value,
        joined_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(owner_employee)
    _record_audit(
        db,
        org.id,
        user.id,
        "organization.created",
        "organization",
        str(org.id),
        {"name": org.name, "creator_role": OrgRole.OWNER.value},
    )
    db.commit()
    db.refresh(org)
    db.refresh(membership)
    logger.info("Organization created: %s by user %s", org.id, user.id)
    return _serialize_org(db, org, membership)


@org_router.get("", response_model=list[OrganizationResponse])
def list_my_organizations(
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """List organizations where the signed-in user holds an active membership."""
    user_uuid = uuid.UUID(current_user_id)
    rows = (
        db.query(Organization, OrganizationMembership)
        .join(
            OrganizationMembership,
            OrganizationMembership.organization_id == Organization.id,
        )
        .filter(
            OrganizationMembership.user_id == user_uuid,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            Organization.is_active.is_(True),
        )
        .order_by(Organization.created_at.asc())
        .all()
    )
    return [_serialize_org(db, org, membership) for org, membership in rows]


@org_router.get("/{org_id}", response_model=OrganizationResponse)
def get_organization(
    org_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, membership = _get_org_and_membership(db, org_id, current_user_id)
    return _serialize_org(db, org, membership)


@org_router.patch("/{org_id}", response_model=OrganizationResponse)
def update_organization(
    org_id: str,
    body: OrganizationUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, membership = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=ADMIN_ROLES
    )
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and not changes["name"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Organization name cannot be empty",
        )
    for field_name, value in changes.items():
        setattr(org, field_name, value)
    org.updated_at = utcnow_naive()
    _record_audit(
        db,
        org.id,
        uuid.UUID(current_user_id),
        "organization.updated",
        "organization",
        str(org.id),
        {"fields": sorted(changes.keys())},
    )
    db.commit()
    db.refresh(org)
    return _serialize_org(db, org, membership)


@org_router.get("/{org_id}/summary", response_model=OrganizationSummaryResponse)
def get_organization_summary(
    org_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Return real server-backed metrics for the active organization."""
    org, membership = _get_org_and_membership(db, org_id, current_user_id)
    now = utcnow_naive()

    emp_counts = dict(
        db.query(Employee.status, func.count(Employee.id))
        .filter(Employee.organization_id == org.id)
        .group_by(Employee.status)
        .all()
    )
    active_emp = int(emp_counts.get(EmployeeStatus.ACTIVE.value, 0))
    on_leave_emp = int(emp_counts.get(EmployeeStatus.ON_LEAVE.value, 0))
    inactive_emp = int(emp_counts.get(EmployeeStatus.INACTIVE.value, 0))

    role_rows = (
        db.query(OrganizationMembership.role, func.count(OrganizationMembership.id))
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .group_by(OrganizationMembership.role)
        .all()
    )
    role_counts = {role: int(cnt) for role, cnt in role_rows}
    active_members = sum(role_counts.values())

    departments_count = (
        db.query(func.count(func.distinct(Employee.department)))
        .filter(
            Employee.organization_id == org.id,
            Employee.department.isnot(None),
            Employee.department != "",
        )
        .scalar()
        or 0
    )

    is_staff = membership.role in STAFF_ROLES
    pending_invites = None
    pending_plans = None
    recent_audits = None
    if is_staff:
        pending_invites = (
            db.query(func.count(OrganizationInvitation.id))
            .filter(
                OrganizationInvitation.organization_id == org.id,
                OrganizationInvitation.status == InvitationStatus.PENDING.value,
                OrganizationInvitation.expires_at > now,
            )
            .scalar()
            or 0
        )
        pending_plans = (
            db.query(func.count(AIActionPlan.id))
            .filter(
                AIActionPlan.organization_id == org.id,
                AIActionPlan.status.in_(
                    [
                        AIActionStatus.PENDING_CONFIRMATION.value,
                        AIActionStatus.NEEDS_CLARIFICATION.value,
                    ]
                ),
                AIActionPlan.expires_at > now,
            )
            .scalar()
            or 0
        )
        recent_audits = (
            db.query(func.count(AuditLog.id))
            .filter(AuditLog.organization_id == org.id)
            .scalar()
            or 0
        )

    return OrganizationSummaryResponse(
        organization_id=org.id,
        organization_name=org.name,
        role=membership.role,  # type: ignore[arg-type]
        active_employees=active_emp,
        on_leave_employees=on_leave_emp,
        inactive_employees=inactive_emp,
        total_employees=active_emp + on_leave_emp + inactive_emp,
        active_members=active_members,
        departments_count=int(departments_count),
        role_counts=role_counts,
        pending_invitations=pending_invites,
        pending_ai_actions=pending_plans,
        recent_audit_events=recent_audits,
        computed_at=now,
    )


# ---------------------------------------------------------------------------
# Memberships & RBAC
# ---------------------------------------------------------------------------


@org_router.get("/{org_id}/members", response_model=list[MembershipResponse])
def list_members(
    org_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(db, org_id, current_user_id)
    rows = (
        db.query(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .order_by(OrganizationMembership.created_at.asc())
        .all()
    )
    return [
        MembershipResponse(
            id=m.id,
            organization_id=m.organization_id,
            user_id=m.user_id,
            full_name=u.full_name,
            email=u.email,
            role=m.role,  # type: ignore[arg-type]
            status=m.status,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m, u in rows
    ]


@org_router.patch(
    "/{org_id}/members/{membership_id}", response_model=MembershipResponse
)
def update_member_role(
    org_id: str,
    membership_id: str,
    body: MembershipRoleUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=ADMIN_ROLES, lock_org=True
    )
    target_uuid = _parse_uuid(membership_id, "Membership not found")
    target = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.id == target_uuid,
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .populate_existing()
        .first()
    )
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        )

    if actor.role == OrgRole.ADMIN.value:
        if target.role in ADMIN_ROLES or body.role in ADMIN_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an organization owner can manage owner or admin roles.",
            )

    if target.role == OrgRole.OWNER.value and body.role != OrgRole.OWNER.value:
        if _count_active_owners(db, org.id) <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot demote the last active owner of the organization.",
            )

    previous_role = target.role
    target.role = body.role
    if body.role not in STAFF_ROLES:
        target.hr_profile = None
    target.updated_at = utcnow_naive()
    _record_audit(
        db,
        org.id,
        actor.user_id,
        "membership.role_updated",
        "membership",
        str(target.id),
        {"previous_role": previous_role, "new_role": body.role},
    )
    db.commit()
    db.refresh(target)
    user = db.get(User, target.user_id)
    return MembershipResponse(
        id=target.id,
        organization_id=target.organization_id,
        user_id=target.user_id,
        full_name=user.full_name if user else "",
        email=user.email if user else "",
        role=target.role,  # type: ignore[arg-type]
        status=target.status,
        created_at=target.created_at,
        updated_at=target.updated_at,
    )


@org_router.delete(
    "/{org_id}/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(
    org_id: str,
    membership_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=ADMIN_ROLES, lock_org=True
    )
    target_uuid = _parse_uuid(membership_id, "Membership not found")
    target = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.id == target_uuid,
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        )
        .populate_existing()
        .first()
    )
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        )

    if actor.role == OrgRole.ADMIN.value and target.role in ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an organization owner can remove owner or admin members.",
        )

    if target.role == OrgRole.OWNER.value and _count_active_owners(db, org.id) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot remove the last active owner of the organization.",
        )

    now = utcnow_naive()
    db.query(TimeEntry).filter(
        TimeEntry.organization_id == org.id,
        TimeEntry.user_id == target.user_id,
        TimeEntry.status.in_(["pending", "open", "draft", "returned"]),
    ).update({TimeEntry.status: "void"}, synchronize_session=False)
    target.status = MembershipStatus.INACTIVE.value
    target.hr_profile = None
    target.updated_at = now
    db.query(LeaveRequest).filter_by(
        organization_id=org.id, user_id=target.user_id, status="pending"
    ).update({LeaveRequest.status: "cancelled"}, synchronize_session=False)

    emp = (
        db.query(Employee)
        .filter(Employee.organization_id == org.id, Employee.membership_id == target.id)
        .first()
    )
    if emp:
        clear_reporting(db, org.id, emp.id)
        cancel_future_shifts(db, org.id, emp.id)
        cancel_future_meetings_for_employee(db, org.id, emp.id)
        emp.status = EmployeeStatus.INACTIVE.value
        emp.updated_at = now

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "membership.removed",
        "membership",
        str(target.id),
        {"removed_role": target.role},
    )
    db.commit()


# ---------------------------------------------------------------------------
# Tenant-Isolated Employee Directory
# ---------------------------------------------------------------------------


@org_router.get("/{org_id}/employees", response_model=EmployeeDirectoryResponse)
def list_employees(
    org_id: str,
    q: Optional[str] = Query(default=None, max_length=120),
    department: Optional[str] = Query(default=None, max_length=100),
    emp_status: Optional[str] = Query(default=None, alias="status", max_length=20),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(db, org_id, current_user_id)

    base_q = db.query(Employee).filter(Employee.organization_id == org.id)
    counts = dict(
        db.query(Employee.status, func.count(Employee.id))
        .filter(Employee.organization_id == org.id)
        .group_by(Employee.status)
        .all()
    )
    departments = [
        row[0]
        for row in db.query(func.distinct(Employee.department))
        .filter(
            Employee.organization_id == org.id,
            Employee.department.isnot(None),
            Employee.department != "",
        )
        .order_by(Employee.department.asc())
        .all()
    ]

    filtered = base_q
    if q and q.strip():
        pattern = f"%{q.strip().lower()}%"
        filtered = filtered.filter(
            or_(
                func.lower(Employee.full_name).like(pattern),
                func.lower(Employee.email).like(pattern),
                func.lower(func.coalesce(Employee.job_title, "")).like(pattern),
                func.lower(func.coalesce(Employee.department, "")).like(pattern),
            )
        )
    if department and department.strip():
        filtered = filtered.filter(Employee.department == department.strip())
    if emp_status and emp_status.strip():
        filtered = filtered.filter(Employee.status == emp_status.strip())

    total = filtered.count()
    employees = (
        filtered.order_by(Employee.full_name.asc(), Employee.created_at.asc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    membership_ids = [e.membership_id for e in employees if e.membership_id]
    role_map: dict[uuid.UUID, str] = {}
    if membership_ids:
        for mid, role in (
            db.query(OrganizationMembership.id, OrganizationMembership.role)
            .filter(
                OrganizationMembership.organization_id == org.id,
                OrganizationMembership.id.in_(membership_ids),
            )
            .all()
        ):
            role_map[mid] = role

    items = [
        EmployeeResponse(
            id=e.id,
            organization_id=e.organization_id,
            user_id=e.user_id,
            membership_id=e.membership_id,
            employee_code=e.employee_code,
            full_name=e.full_name,
            email=e.email,
            job_title=e.job_title,
            department=e.department,
            location=e.location,
            role=role_map.get(e.membership_id) if e.membership_id else None,
            status=e.status,  # type: ignore[arg-type]
            joined_at=e.joined_at,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )
        for e in employees
    ]

    return EmployeeDirectoryResponse(
        items=items,
        total=total,
        active_count=int(counts.get(EmployeeStatus.ACTIVE.value, 0)),
        on_leave_count=int(counts.get(EmployeeStatus.ON_LEAVE.value, 0)),
        inactive_count=int(counts.get(EmployeeStatus.INACTIVE.value, 0)),
        departments=departments,
    )


@org_router.get("/{org_id}/employees/{employee_id}", response_model=EmployeeResponse)
def get_employee(
    org_id: str,
    employee_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(db, org_id, current_user_id)
    emp_uuid = _parse_uuid(employee_id, "Employee not found")
    emp = (
        db.query(Employee)
        .filter(Employee.id == emp_uuid, Employee.organization_id == org.id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    role = None
    if emp.membership_id:
        mem = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.id == emp.membership_id,
                OrganizationMembership.organization_id == org.id,
            )
            .first()
        )
        role = mem.role if mem else None

    return EmployeeResponse(
        id=emp.id,
        organization_id=emp.organization_id,
        user_id=emp.user_id,
        membership_id=emp.membership_id,
        employee_code=emp.employee_code,
        full_name=emp.full_name,
        email=emp.email,
        job_title=emp.job_title,
        department=emp.department,
        location=emp.location,
        role=role,
        status=emp.status,  # type: ignore[arg-type]
        joined_at=emp.joined_at,
        created_at=emp.created_at,
        updated_at=emp.updated_at,
    )


@org_router.patch("/{org_id}/employees/{employee_id}", response_model=EmployeeResponse)
def update_employee(
    org_id: str,
    employee_id: str,
    body: EmployeeUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES, lock_org=True
    )
    emp_uuid = _parse_uuid(employee_id, "Employee not found")
    emp = (
        db.query(Employee)
        .filter(Employee.id == emp_uuid, Employee.organization_id == org.id)
        .first()
    )
    if not emp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found"
        )

    changes = body.model_dump(exclude_unset=True)
    if "full_name" in changes and not changes["full_name"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Full name cannot be empty",
        )
    if "status" in changes and changes["status"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Status cannot be null",
        )
    for field_name, value in changes.items():
        setattr(emp, field_name, value)
    if emp.status == EmployeeStatus.INACTIVE.value:
        clear_reporting(db, org.id, emp.id)
        cancel_future_shifts(db, org.id, emp.id)
        cancel_future_meetings_for_employee(db, org.id, emp.id)
    emp.updated_at = utcnow_naive()
    _record_audit(
        db,
        org.id,
        actor.user_id,
        "employee.updated",
        "employee",
        str(emp.id),
        {"fields": sorted(changes.keys())},
    )
    db.commit()
    db.refresh(emp)

    role = None
    if emp.membership_id:
        mem = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.id == emp.membership_id,
                OrganizationMembership.organization_id == org.id,
            )
            .first()
        )
        role = mem.role if mem else None

    return EmployeeResponse(
        id=emp.id,
        organization_id=emp.organization_id,
        user_id=emp.user_id,
        membership_id=emp.membership_id,
        employee_code=emp.employee_code,
        full_name=emp.full_name,
        email=emp.email,
        job_title=emp.job_title,
        department=emp.department,
        location=emp.location,
        role=role,
        status=emp.status,  # type: ignore[arg-type]
        joined_at=emp.joined_at,
        created_at=emp.created_at,
        updated_at=emp.updated_at,
    )


# ---------------------------------------------------------------------------
# Invitations (org-scoped management + user-scoped preview/accept)
# ---------------------------------------------------------------------------


@org_router.get("/{org_id}/invitations", response_model=list[InvitationResponse])
def list_invitations(
    org_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    rows = (
        db.query(OrganizationInvitation)
        .filter(OrganizationInvitation.organization_id == org.id)
        .order_by(OrganizationInvitation.created_at.desc())
        .limit(100)
        .all()
    )
    return [_serialize_invitation(row) for row in rows]


@org_router.post(
    "/{org_id}/invitations/{invitation_id}/revoke", response_model=InvitationResponse
)
def revoke_invitation(
    org_id: str,
    invitation_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES, lock_org=True
    )
    inv_uuid = _parse_uuid(invitation_id, "Invitation not found")
    inv = (
        db.query(OrganizationInvitation)
        .filter(
            OrganizationInvitation.id == inv_uuid,
            OrganizationInvitation.organization_id == org.id,
        )
        .populate_existing()
        .first()
    )
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found"
        )

    _assert_can_invite_role(actor.role, inv.role)

    if (
        inv.status != InvitationStatus.PENDING.value
        or inv.accepted_at is not None
        or inv.revoked_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending invitations can be revoked.",
        )

    now = utcnow_naive()
    revoked = db.execute(
        update(OrganizationInvitation)
        .where(
            OrganizationInvitation.id == inv.id,
            OrganizationInvitation.organization_id == org.id,
            OrganizationInvitation.status == InvitationStatus.PENDING.value,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        )
        .values(
            status=InvitationStatus.REVOKED.value,
            revoked_at=now,
            updated_at=now,
        )
    )
    if revoked.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending invitations can be revoked.",
        )

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "invitation.revoked",
        "invitation",
        str(inv.id),
        {"email": inv.email, "role": inv.role},
    )
    db.commit()
    db.refresh(inv)
    return _serialize_invitation(inv)


def _lookup_valid_invitation(
    db: Session,
    raw_token: str,
    current_user: User,
    locked_org: Optional[Organization] = None,
) -> tuple[OrganizationInvitation, Organization]:
    token_hash = hash_invite_token(raw_token)
    inv_q = db.query(OrganizationInvitation).filter(
        OrganizationInvitation.token_hash == token_hash
    )
    if locked_org is not None:
        inv_q = inv_q.filter(
            OrganizationInvitation.organization_id == locked_org.id
        ).populate_existing()
    inv = inv_q.first()
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired invitation.",
        )

    now = utcnow_naive()
    if (
        inv.revoked_at is not None
        or inv.accepted_at is not None
        or inv.status != InvitationStatus.PENDING.value
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This invitation is no longer active.",
        )

    if inv.expires_at <= now:
        expired = db.execute(
            update(OrganizationInvitation)
            .where(
                OrganizationInvitation.id == inv.id,
                OrganizationInvitation.status == InvitationStatus.PENDING.value,
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.revoked_at.is_(None),
                OrganizationInvitation.expires_at <= now,
            )
            .values(
                status=InvitationStatus.EXPIRED.value,
                updated_at=now,
            )
        )
        if expired.rowcount == 1:
            if db.info.get("registering"):
                db.rollback()
            else:
                db.commit()
        else:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This invitation is no longer active.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has expired.",
        )

    # Strict email match prevents account spoofing and unauthorized redemption.
    if current_user.email.strip().lower() != inv.email.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation was issued for a different email address.",
        )

    if locked_org is not None:
        org = locked_org if locked_org.is_active else None
    else:
        org = (
            db.query(Organization)
            .filter(
                Organization.id == inv.organization_id, Organization.is_active.is_(True)
            )
            .first()
        )
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired invitation.",
        )

    return inv, org


@invite_router.post("/preview", response_model=InvitationPreviewResponse)
def preview_invitation(
    body: InvitationTokenRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Preview an invitation if and only if the token matches the signed-in user's email."""
    user = db.get(User, uuid.UUID(current_user_id))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    inv, org = _lookup_valid_invitation(db, body.token, user)
    return InvitationPreviewResponse(
        organization_name=org.name,
        email=inv.email,
        role=inv.role,  # type: ignore[arg-type]
        department=inv.department,
        job_title=inv.job_title,
        expires_at=inv.expires_at,
    )


@invite_router.post("/accept")
def accept_invitation(
    body: InvitationTokenRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Atomically redeem a single-use invitation for the matching authenticated user."""
    user_uuid = _parse_uuid(current_user_id, "Authentication required")
    # Lock the user row before the organization row (global order: user -> org)
    # so acceptance serializes against account deletion without deadlocking.
    user = _lock_user(db, user_uuid)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    # Resolve target org_id as a scalar first, lock the organization row, and then
    # perform fresh reads so acceptance cannot race solo-org deletion or revocation.
    token_hash = hash_invite_token(body.token)
    org_id = (
        db.query(OrganizationInvitation.organization_id)
        .filter(OrganizationInvitation.token_hash == token_hash)
        .scalar()
    )
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired invitation.",
        )

    locked_org = _lock_organization(db, org_id)
    if not locked_org or not locked_org.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired invitation.",
        )

    inv, org = _lookup_valid_invitation(db, body.token, user, locked_org=locked_org)
    now = utcnow_naive()

    # Check existing active membership before claiming token.
    existing_membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == user.id,
        )
        .populate_existing()
        .first()
    )
    if (
        existing_membership
        and existing_membership.status == MembershipStatus.ACTIVE.value
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already an active member of this organization.",
        )

    # Atomically claim single-use invitation (prevents replay / race conditions).
    claim = db.execute(
        update(OrganizationInvitation)
        .where(
            OrganizationInvitation.id == inv.id,
            OrganizationInvitation.organization_id == org.id,
            OrganizationInvitation.status == InvitationStatus.PENDING.value,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
            OrganizationInvitation.expires_at > now,
        )
        .values(
            status=InvitationStatus.ACCEPTED.value,
            accepted_at=now,
            accepted_by_user_id=user.id,
            updated_at=now,
        )
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This invitation has already been used or revoked.",
        )

    if existing_membership:
        existing_membership.role = inv.role
        existing_membership.status = MembershipStatus.ACTIVE.value
        existing_membership.updated_at = now
        membership = existing_membership
    else:
        membership = OrganizationMembership(
            organization_id=org.id,
            user_id=user.id,
            role=inv.role,
            status=MembershipStatus.ACTIVE.value,
            created_at=now,
            updated_at=now,
        )
        db.add(membership)
    db.flush()

    email_norm = user.email.strip().lower()
    employee = (
        db.query(Employee)
        .filter(Employee.organization_id == org.id, Employee.email == email_norm)
        .first()
    )
    if employee:
        employee.user_id = user.id
        employee.membership_id = membership.id
        employee.status = EmployeeStatus.ACTIVE.value
        if inv.full_name and not employee.full_name:
            employee.full_name = inv.full_name
        if inv.department:
            employee.department = inv.department
        if inv.job_title:
            employee.job_title = inv.job_title
        employee.updated_at = now
    else:
        employee = Employee(
            organization_id=org.id,
            user_id=user.id,
            membership_id=membership.id,
            full_name=inv.full_name or user.full_name,
            email=email_norm,
            job_title=inv.job_title,
            department=inv.department,
            status=EmployeeStatus.ACTIVE.value,
            joined_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(employee)
    db.flush()

    _record_audit(
        db,
        org.id,
        user.id,
        "invitation.accepted",
        "invitation",
        str(inv.id),
        {
            "role": inv.role,
            "membership_id": str(membership.id),
            "employee_id": str(employee.id),
        },
    )
    db.commit()
    db.refresh(org)
    db.refresh(membership)
    db.refresh(employee)

    return {
        "organization": _serialize_org(db, org, membership).model_dump(mode="json"),
        "employee": {
            "id": str(employee.id),
            "organization_id": str(employee.organization_id),
            "full_name": employee.full_name,
            "email": employee.email,
            "job_title": employee.job_title,
            "department": employee.department,
            "role": membership.role,
            "status": employee.status,
        },
    }


# ---------------------------------------------------------------------------
# Veymant AI Authorized Actions (Plan -> Explicit Confirm / Cancel -> Audit)
# ---------------------------------------------------------------------------


@org_router.post(
    "/{org_id}/ai/actions/plan",
    response_model=AIActionPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def plan_ai_action(
    org_id: str,
    body: AIActionPlanRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Deterministically parse a constrained invite instruction into a durable plan."""
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )

    if (
        not (org.operating_settings or {})
        .get("automation", {})
        .get("invite_planning", True)
    ):
        raise HTTPException(
            403, "Invitation planning is disabled by this organization."
        )
    overrides = body.overrides
    parsed = parse_invite_instruction(
        body.instruction,
        override_email=str(overrides.email) if overrides and overrides.email else None,
        override_role=overrides.role if overrides else None,
        override_full_name=overrides.full_name if overrides else None,
        override_department=overrides.department if overrides else None,
        override_job_title=overrides.job_title if overrides else None,
    )

    if parsed.escalation_attempt:
        _record_audit(
            db,
            org.id,
            actor.user_id,
            "ai_action.denied",
            "ai_action_plan",
            None,
            {"reason": "privileged_role_blocked", "actor_role": actor.role},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=parsed.error_message
        )

    if not parsed.supported:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=parsed.error_message
        )

    # Enforce invite RBAC immediately when a target role is identified.
    target_role = parsed.parsed_params.get("role")
    if target_role:
        try:
            _assert_can_invite_role(actor.role, target_role)
        except HTTPException:
            _record_audit(
                db,
                org.id,
                actor.user_id,
                "ai_action.denied",
                "ai_action_plan",
                None,
                {
                    "reason": "role_not_permitted",
                    "actor_role": actor.role,
                    "target_role": target_role,
                },
            )
            db.commit()
            raise

    now = utcnow_naive()
    plan_status = (
        AIActionStatus.NEEDS_CLARIFICATION.value
        if parsed.missing_fields
        else AIActionStatus.PENDING_CONFIRMATION.value
    )
    plan = AIActionPlan(
        organization_id=org.id,
        actor_user_id=actor.user_id,
        action_type=SUPPORTED_ACTION_TYPE,
        raw_instruction=body.instruction.strip(),
        status=plan_status,
        parsed_params=parsed.parsed_params,
        missing_fields=parsed.missing_fields,
        clarification_message=parsed.clarification_message,
        summary=parsed.summary,
        expires_at=now + timedelta(minutes=AI_PLAN_EXPIRE_MINUTES),
        result_summary={},
        created_at=now,
        updated_at=now,
    )
    db.add(plan)
    db.flush()

    audit_action = (
        "ai_action.clarification_needed"
        if parsed.missing_fields
        else "ai_action.planned"
    )
    _record_audit(
        db,
        org.id,
        actor.user_id,
        audit_action,
        "ai_action_plan",
        str(plan.id),
        {
            "action_type": plan.action_type,
            "target_email": parsed.parsed_params.get("email"),
            "target_role": target_role,
            "missing_fields": parsed.missing_fields,
        },
    )
    db.commit()
    db.refresh(plan)
    return _serialize_plan(plan)


@org_router.get("/{org_id}/ai/actions", response_model=list[AIActionPlanResponse])
def list_ai_actions(
    org_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    rows = (
        db.query(AIActionPlan)
        .filter(AIActionPlan.organization_id == org.id)
        .order_by(AIActionPlan.created_at.desc())
        .limit(50)
        .all()
    )
    return [_serialize_plan(row) for row in rows]


@org_router.get("/{org_id}/ai/actions/{plan_id}", response_model=AIActionPlanResponse)
def get_ai_action(
    org_id: str,
    plan_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    plan_uuid = _parse_uuid(plan_id, "Action plan not found")
    plan = (
        db.query(AIActionPlan)
        .filter(AIActionPlan.id == plan_uuid, AIActionPlan.organization_id == org.id)
        .first()
    )
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action plan not found"
        )
    return _serialize_plan(plan)


@org_router.post(
    "/{org_id}/ai/actions/{plan_id}/confirm", response_model=AIActionConfirmResponse
)
def confirm_ai_action(
    org_id: str,
    plan_id: str,
    body: AIActionConfirmRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Explicitly confirm and idempotently execute a pending Veymant AI action plan."""
    # Lock the organization row first so confirmation is serialized against
    # concurrent role downgrades, member removals, cancellations, and sibling invites.
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES, lock_org=True
    )
    if (
        not (org.operating_settings or {})
        .get("automation", {})
        .get("invite_planning", True)
    ):
        raise HTTPException(
            403, "Invitation execution is disabled by this organization."
        )
    plan_uuid = _parse_uuid(plan_id, "Action plan not found")
    plan = (
        db.query(AIActionPlan)
        .filter(AIActionPlan.id == plan_uuid, AIActionPlan.organization_id == org.id)
        .populate_existing()
        .first()
    )
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action plan not found"
        )

    if plan.actor_user_id != actor.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the user who created this plan can confirm it.",
        )

    # Idempotent replay handling (never re-exposes the raw invite token).
    if plan.status == AIActionStatus.EXECUTED.value:
        if plan.idempotency_key == body.idempotency_key:
            inv_id = (plan.result_summary or {}).get("invitation_id")
            inv = None
            if inv_id:
                inv = (
                    db.query(OrganizationInvitation)
                    .filter(
                        OrganizationInvitation.id == uuid.UUID(inv_id),
                        OrganizationInvitation.organization_id == org.id,
                    )
                    .first()
                )
            return AIActionConfirmResponse(
                plan=_serialize_plan(plan),
                already_executed=True,
                invitation=_serialize_invitation(inv) if inv else None,
                invite_code=None,
                invite_url=None,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This action plan has already been executed.",
        )

    if plan.status == AIActionStatus.CANCELLED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This action plan was cancelled.",
        )
    if plan.status == AIActionStatus.NEEDS_CLARIFICATION.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This action plan needs clarification before it can be confirmed.",
        )

    now = utcnow_naive()
    if plan.expires_at <= now:
        expired = db.execute(
            update(AIActionPlan)
            .where(
                AIActionPlan.id == plan.id,
                AIActionPlan.organization_id == org.id,
                AIActionPlan.status == AIActionStatus.PENDING_CONFIRMATION.value,
                AIActionPlan.expires_at <= now,
            )
            .values(
                status=AIActionStatus.EXPIRED.value,
                updated_at=now,
            )
        )
        if expired.rowcount == 1:
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This action plan has expired.",
            )
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Action plan state changed concurrently.",
        )

    if plan.status != AIActionStatus.PENDING_CONFIRMATION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This action plan cannot be executed.",
        )

    params = plan.parsed_params or {}
    email = (params.get("email") or "").strip().lower()
    role = (params.get("role") or "").strip().lower()
    if not email or role not in ROLE_RANK:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid action plan parameters.",
        )

    # Re-validate RBAC at execution time (protects against role downgrade after planning).
    _assert_can_invite_role(actor.role, role)

    # Ensure idempotency_key is not already bound to another plan for this org + actor.
    key_owner = (
        db.query(AIActionPlan.id)
        .filter(
            AIActionPlan.organization_id == org.id,
            AIActionPlan.actor_user_id == actor.user_id,
            AIActionPlan.idempotency_key == body.idempotency_key,
            AIActionPlan.id != plan.id,
        )
        .first()
    )
    if key_owner:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This idempotency key has already been used for another action.",
        )

    # Reject if user with this email is already an active member of this org.
    already_member = (
        db.query(OrganizationMembership.id)
        .join(User, User.id == OrganizationMembership.user_id)
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            func.lower(User.email) == email,
        )
        .first()
    )
    if already_member:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{email} is already an active member of this organization.",
        )

    try:
        # Explicitly expire stale pending invitations for this org/email first so
        # the partial unique index uq_org_invitations_org_email_pending allows re-inviting.
        db.execute(
            update(OrganizationInvitation)
            .where(
                OrganizationInvitation.organization_id == org.id,
                func.lower(OrganizationInvitation.email) == email,
                OrganizationInvitation.status == InvitationStatus.PENDING.value,
                OrganizationInvitation.revoked_at.is_(None),
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.expires_at <= now,
            )
            .values(
                status=InvitationStatus.EXPIRED.value,
                updated_at=now,
            )
        )
        db.flush()

        # Reject if an active pending invitation already exists for this email.
        existing_invite = (
            db.query(OrganizationInvitation.id)
            .filter(
                OrganizationInvitation.organization_id == org.id,
                func.lower(OrganizationInvitation.email) == email,
                OrganizationInvitation.status == InvitationStatus.PENDING.value,
                OrganizationInvitation.revoked_at.is_(None),
                OrganizationInvitation.expires_at > now,
            )
            .first()
        )
        if existing_invite:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A pending invitation already exists for {email}. Revoke it first to issue a new one.",
            )

        # Atomically claim the plan before creating side effects.
        claim = db.execute(
            update(AIActionPlan)
            .where(
                AIActionPlan.id == plan.id,
                AIActionPlan.organization_id == org.id,
                AIActionPlan.status == AIActionStatus.PENDING_CONFIRMATION.value,
                AIActionPlan.expires_at > now,
            )
            .values(
                status=AIActionStatus.EXECUTED.value,
                idempotency_key=body.idempotency_key,
                confirmed_by_user_id=actor.user_id,
                confirmed_at=now,
                executed_at=now,
                updated_at=now,
            )
        )
        if claim.rowcount != 1:
            db.rollback()
            refreshed = db.get(AIActionPlan, plan.id)
            if (
                refreshed
                and refreshed.organization_id == org.id
                and refreshed.actor_user_id == actor.user_id
                and refreshed.status == AIActionStatus.EXECUTED.value
                and refreshed.idempotency_key == body.idempotency_key
            ):
                return AIActionConfirmResponse(
                    plan=_serialize_plan(refreshed),
                    already_executed=True,
                    invitation=None,
                    invite_code=None,
                    invite_url=None,
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Action plan state changed concurrently.",
            )

        raw_token = _generate_invite_token()
        inv = OrganizationInvitation(
            organization_id=org.id,
            email=email,
            full_name=params.get("full_name"),
            role=role,
            department=params.get("department"),
            job_title=params.get("job_title"),
            token_hash=hash_invite_token(raw_token),
            status=InvitationStatus.PENDING.value,
            invited_by_user_id=actor.user_id,
            expires_at=now + timedelta(hours=INVITE_EXPIRE_HOURS),
            created_at=now,
            updated_at=now,
        )
        db.add(inv)
        db.flush()

        result_summary = {
            "invitation_id": str(inv.id),
            "email": inv.email,
            "role": inv.role,
            "department": inv.department,
            "job_title": inv.job_title,
            "expires_at": inv.expires_at.isoformat(),
        }
        db.execute(
            update(AIActionPlan)
            .where(AIActionPlan.id == plan.id)
            .values(result_summary=result_summary)
        )

        _record_audit(
            db,
            org.id,
            actor.user_id,
            "ai_action.confirmed",
            "ai_action_plan",
            str(plan.id),
            {
                "action_type": plan.action_type,
                "invitation_id": str(inv.id),
                "email": inv.email,
                "role": inv.role,
            },
        )
        _record_audit(
            db,
            org.id,
            actor.user_id,
            "invitation.created",
            "invitation",
            str(inv.id),
            {"email": inv.email, "role": inv.role, "source": "orgix_ai_action"},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A duplicate action execution or pending invitation already exists.",
        )

    db.refresh(plan)
    db.refresh(inv)
    # Intentionally log IDs only; never log raw_token or invite URL.
    logger.info(
        "AI invite action executed: org=%s plan=%s invitation=%s",
        org.id,
        plan.id,
        inv.id,
    )

    return AIActionConfirmResponse(
        plan=_serialize_plan(plan),
        already_executed=False,
        invitation=_serialize_invitation(inv),
        invite_code=raw_token,
        invite_url=build_invite_url(raw_token),
    )


@org_router.post(
    "/{org_id}/ai/actions/{plan_id}/cancel", response_model=AIActionPlanResponse
)
def cancel_ai_action(
    org_id: str,
    plan_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES, lock_org=True
    )
    plan_uuid = _parse_uuid(plan_id, "Action plan not found")
    plan = (
        db.query(AIActionPlan)
        .filter(AIActionPlan.id == plan_uuid, AIActionPlan.organization_id == org.id)
        .populate_existing()
        .first()
    )
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action plan not found"
        )

    if plan.actor_user_id != actor.user_id and actor.role != OrgRole.OWNER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the plan creator or an organization owner can cancel this plan.",
        )

    cancellable = [
        AIActionStatus.PENDING_CONFIRMATION.value,
        AIActionStatus.NEEDS_CLARIFICATION.value,
    ]
    if plan.status not in cancellable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending or clarification plans can be cancelled.",
        )

    now = utcnow_naive()
    cancelled = db.execute(
        update(AIActionPlan)
        .where(
            AIActionPlan.id == plan.id,
            AIActionPlan.organization_id == org.id,
            AIActionPlan.status.in_(cancellable),
        )
        .values(
            status=AIActionStatus.CANCELLED.value,
            cancelled_at=now,
            updated_at=now,
        )
    )
    if cancelled.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending or clarification plans can be cancelled.",
        )

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "ai_action.cancelled",
        "ai_action_plan",
        str(plan.id),
        {"action_type": plan.action_type},
    )
    db.commit()
    db.refresh(plan)
    return _serialize_plan(plan)


# ---------------------------------------------------------------------------
# Audit Logs
# ---------------------------------------------------------------------------


@org_router.get("/{org_id}/audit-logs", response_model=list[AuditLogResponse])
def list_audit_logs(
    org_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    rows = (
        db.query(AuditLog, User.full_name)
        # Older submission events may still have a global applicant link.
        .outerjoin(
            User,
            and_(
                User.id == AuditLog.actor_user_id,
                AuditLog.action != "job_application.submitted",
            ),
        )
        .filter(AuditLog.organization_id == org.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    from app.models.meeting import PRIVATE_MEETING_TYPES, Meeting, MeetingParticipant

    my_emp = (
        db.query(Employee.id)
        .filter_by(organization_id=org.id, user_id=uuid.UUID(current_user_id))
        .first()
    )
    my_emp_id = my_emp[0] if my_emp else None
    private_meeting_ids = {
        str(mid): (org_emp_id == my_emp_id)
        for mid, org_emp_id in db.query(
            Meeting.id, Meeting.organizer_employee_id
        ).filter(
            Meeting.organization_id == org.id,
            Meeting.meeting_type.in_(tuple(PRIVATE_MEETING_TYPES)),
        )
    }
    participating_private = set()
    if my_emp_id and private_meeting_ids:
        participating_private = {
            str(mid)
            for (mid,) in db.query(MeetingParticipant.meeting_id).filter(
                MeetingParticipant.organization_id == org.id,
                MeetingParticipant.employee_id == my_emp_id,
            )
        }

    results = []
    for entry, actor_name in rows:
        is_private_mtg = (
            entry.target_type in ("hr_meeting", "meeting")
            and entry.target_id in private_meeting_ids
        )
        hide_private = is_private_mtg and not (
            private_meeting_ids[entry.target_id]
            or entry.target_id in participating_private
        )
        if hide_private:
            results.append(
                AuditLogResponse(
                    id=entry.id,
                    organization_id=entry.organization_id,
                    actor_user_id=None,
                    actor_name="Restricted",
                    action="meeting.private_event",
                    target_type="hr_meeting",
                    target_id=None,
                    metadata_json={"restricted": True},
                    created_at=entry.created_at,
                )
            )
        else:
            results.append(
                AuditLogResponse(
                    id=entry.id,
                    organization_id=entry.organization_id,
                    actor_user_id=(
                        None
                        if entry.action == "job_application.submitted"
                        else entry.actor_user_id
                    ),
                    actor_name=actor_name,
                    action=entry.action,
                    target_type=entry.target_type,
                    target_id=entry.target_id,
                    metadata_json=entry.metadata_json or {},
                    created_at=entry.created_at,
                )
            )
    return results
