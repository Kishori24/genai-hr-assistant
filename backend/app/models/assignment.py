"""Tenant-bound employee work and its review history."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class Assignment(Base):
    __tablename__ = "employee_assignments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
        ),
        sa.Index("ix_assignment_queue", "organization_id", "status", "employee_id"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    employee_id = sa.Column(sa.Uuid, nullable=False)
    recipient_id = sa.Column(sa.Uuid, nullable=False)
    kind = sa.Column(sa.String(24), nullable=False)
    title = sa.Column(sa.String(160), nullable=False)
    instructions = sa.Column(sa.Text, nullable=False)
    due = sa.Column(sa.Date, nullable=False)
    status = sa.Column(sa.String(24), nullable=False, default="assigned")
    revision = sa.Column(sa.Integer, nullable=False, default=1)
    history = sa.Column(sa.JSON, nullable=False)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
