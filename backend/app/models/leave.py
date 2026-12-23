import uuid

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class LeavePolicy(Base):
    __tablename__ = "leave_policies"
    __table_args__ = (
        sa.CheckConstraint("allowance BETWEEN 0 AND 366", name="ck_leave_allowance"),
    )
    organization_id = sa.Column(
        sa.Uuid, sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    year = sa.Column(sa.Integer, primary_key=True)
    working_days = sa.Column(sa.JSON)
    source_version = sa.Column(sa.Integer)
    allowance = sa.Column(sa.Integer, nullable=False)
    holidays = sa.Column(sa.JSON, nullable=False)
    revision = sa.Column(sa.Integer, nullable=False, default=1)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class LeaveRequest(Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "year"],
            ["leave_policies.organization_id", "leave_policies.year"],
            ondelete="CASCADE",
            name="fk_leave_policy",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            ondelete="CASCADE",
            name="fk_leave_member",
        ),
        sa.CheckConstraint("kind IN ('paid','unpaid')", name="ck_leave_kind"),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled')",
            name="ck_leave_status",
        ),
        sa.CheckConstraint(
            "days > 0 AND end_date >= start_date", name="ck_leave_dates"
        ),
        sa.Index("ix_leave_balance", "organization_id", "year", "user_id", "status"),
        sa.Index("ix_leave_queue", "organization_id", "status", "created_at"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    year = sa.Column(sa.Integer, nullable=False)
    user_id = sa.Column(sa.Uuid, nullable=False)
    kind = sa.Column(sa.String(10), nullable=False)
    start_date = sa.Column(sa.Date, nullable=False)
    end_date = sa.Column(sa.Date, nullable=False)
    days = sa.Column(sa.Integer, nullable=False)
    status = sa.Column(sa.String(12), nullable=False, default="pending")
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
