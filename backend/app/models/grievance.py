"""Confidential employee grievance records and private two-way HR case threads."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive

GRIEVANCE_CATEGORIES = (
    "harassment",
    "discrimination",
    "ethics",
    "workplace_safety",
    "compensation",
    "manager_conduct",
    "policy_violation",
    "other",
)
GRIEVANCE_SEVERITIES = ("low", "medium", "high", "critical")
GRIEVANCE_STATUSES = ("submitted", "under_review", "resolved", "closed")

_CAT_CHECK = "category IN (" + ", ".join(f"'{c}'" for c in GRIEVANCE_CATEGORIES) + ")"
_SEV_CHECK = "severity IN (" + ", ".join(f"'{s}'" for s in GRIEVANCE_SEVERITIES) + ")"
_STATUS_CHECK = "status IN (" + ", ".join(f"'{s}'" for s in GRIEVANCE_STATUSES) + ")"


class Grievance(Base):
    __tablename__ = "hr_grievances"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_grievance_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["users.id"],
            name="fk_grievance_reporter",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_hr_user_id"],
            ["users.id"],
            name="fk_grievance_assignee",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_grievance_org_id"),
        sa.UniqueConstraint(
            "organization_id", "case_number", name="uq_grievance_case_number"
        ),
        sa.CheckConstraint(_CAT_CHECK, name="ck_grievance_category"),
        sa.CheckConstraint(_SEV_CHECK, name="ck_grievance_severity"),
        sa.CheckConstraint(_STATUS_CHECK, name="ck_grievance_status"),
        sa.CheckConstraint("revision >= 1", name="ck_grievance_revision"),
        sa.CheckConstraint(
            "(is_anonymous = false) OR (reporter_user_id IS NULL)",
            name="ck_grievance_anonymous_unlinked",
        ),
        sa.Index("ix_grievance_org_status", "organization_id", "status", "created_at"),
        sa.Index("ix_grievance_org_reporter", "organization_id", "reporter_user_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    case_number = sa.Column(sa.String(20), nullable=False)
    category = sa.Column(sa.String(32), nullable=False)
    severity = sa.Column(
        sa.String(16), nullable=False, default="medium", server_default="medium"
    )
    status = sa.Column(
        sa.String(24), nullable=False, default="submitted", server_default="submitted"
    )
    subject = sa.Column(sa.String(160), nullable=False)
    description = sa.Column(sa.Text, nullable=False)
    is_anonymous = sa.Column(
        sa.Boolean, nullable=False, default=False, server_default=sa.false()
    )
    reporter_user_id = sa.Column(sa.Uuid, nullable=True)
    tracking_token_hash = sa.Column(sa.String(128), nullable=True)
    assigned_hr_user_id = sa.Column(sa.Uuid, nullable=True)
    internal_notes = sa.Column(sa.Text, nullable=True)
    resolution_note = sa.Column(sa.Text, nullable=True)
    revision = sa.Column(sa.Integer, nullable=False, default=1, server_default="1")
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
    resolved_at = sa.Column(sa.DateTime, nullable=True)


class GrievanceMessage(Base):
    __tablename__ = "hr_grievance_messages"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "grievance_id"],
            ["hr_grievances.organization_id", "hr_grievances.id"],
            name="fk_grievance_msg_case",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sender_user_id"],
            ["users.id"],
            name="fk_grievance_msg_sender",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "sender_role IN ('reporter', 'hr')", name="ck_grievance_msg_role"
        ),
        sa.Index(
            "ix_grievance_msg_case", "organization_id", "grievance_id", "created_at"
        ),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    grievance_id = sa.Column(sa.Uuid, nullable=False)
    sender_role = sa.Column(sa.String(16), nullable=False)
    sender_user_id = sa.Column(sa.Uuid, nullable=True)
    body = sa.Column(sa.Text, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
