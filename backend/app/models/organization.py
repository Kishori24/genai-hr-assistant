import enum
import uuid
from datetime import datetime, timezone

from database import Base
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OrgRole(str, enum.Enum):
    """Tenant-scoped roles.

    ``platform_admin`` is intentionally reserved outside tenant memberships
    and cannot be granted through public registration or organization endpoints.
    """

    OWNER = "owner"
    ADMIN = "admin"
    HR = "hr"
    EMPLOYEE = "employee"


class MembershipStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class EmployeeStatus(str, enum.Enum):
    ACTIVE = "active"
    ON_LEAVE = "on_leave"
    INACTIVE = "inactive"


class InvitationStatus(str, enum.Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"


class AIActionStatus(str, enum.Enum):
    NEEDS_CLARIFICATION = "needs_clarification"
    PENDING_CONFIRMATION = "pending_confirmation"
    EXECUTED = "executed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    FAILED = "failed"


class Organization(Base):
    __tablename__ = "organizations"
    operating_settings = Column(JSON)
    policy_review_required = Column(Boolean, nullable=False, server_default="0")

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(120), nullable=False)
    slug = Column(String(80), unique=True, nullable=False, index=True)
    industry = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    created_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "user_id", name="uq_org_membership_org_user"
        ),
        CheckConstraint(
            "role IN ('owner', 'admin', 'hr', 'employee')",
            name="ck_org_membership_role",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive')",
            name="ck_org_membership_status",
        ),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(String(20), nullable=False, default=OrgRole.EMPLOYEE.value)
    hr_profile = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default=MembershipStatus.ACTIVE.value)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("organization_id", "email", name="uq_employees_org_email"),
        Index("uq_employee_org_id", "organization_id", "id", unique=True),
        CheckConstraint(
            "status IN ('active', 'on_leave', 'inactive')",
            name="ck_employees_status",
        ),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    membership_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organization_memberships.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    employee_code = Column(String(40), nullable=True)
    full_name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    job_title = Column(String(120), nullable=True)
    department = Column(String(100), nullable=True)
    location = Column(String(160), nullable=True)
    status = Column(String(20), nullable=False, default=EmployeeStatus.ACTIVE.value)
    joined_at = Column(DateTime, default=utcnow_naive, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


class OrganizationInvitation(Base):
    __tablename__ = "organization_invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner', 'admin', 'hr', 'employee')",
            name="ck_org_invitations_role",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'revoked', 'expired')",
            name="ck_org_invitations_status",
        ),
        Index(
            "uq_org_invitations_org_email_pending",
            "organization_id",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email = Column(String(255), nullable=False, index=True)
    full_name = Column(String(255), nullable=True)
    role = Column(String(20), nullable=False)
    department = Column(String(100), nullable=True)
    job_title = Column(String(120), nullable=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    status = Column(String(20), nullable=False, default=InvitationStatus.PENDING.value)
    invited_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    accepted_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at = Column(DateTime, nullable=False, index=True)
    accepted_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


class AIActionPlan(Base):
    __tablename__ = "ai_action_plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('needs_clarification', 'pending_confirmation', 'executed', 'cancelled', 'expired', 'failed')",
            name="ck_ai_action_plans_status",
        ),
        UniqueConstraint(
            "organization_id",
            "actor_user_id",
            "idempotency_key",
            name="uq_ai_action_plans_org_actor_idem",
        ),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action_type = Column(String(50), nullable=False, default="invite_employee")
    raw_instruction = Column(Text, nullable=False)
    status = Column(
        String(32), nullable=False, default=AIActionStatus.PENDING_CONFIRMATION.value
    )
    parsed_params = Column(JSON, nullable=False, default=dict)
    missing_fields = Column(JSON, nullable=False, default=list)
    clarification_message = Column(Text, nullable=True)
    summary = Column(Text, nullable=False)
    idempotency_key = Column(String(128), nullable=True, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    confirmed_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    confirmed_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=True)
    result_summary = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action = Column(String(80), nullable=False, index=True)
    target_type = Column(String(50), nullable=False)
    target_id = Column(String(64), nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False, index=True)
