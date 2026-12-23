from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class Shift(Base):
    __tablename__ = "work_shifts"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_shift_employee",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("ends_at > starts_at", name="ck_shift_interval"),
        sa.Index("ix_shift_employee", "organization_id", "employee_id", "starts_at"),
        sa.Index("ix_shift_schedule", "organization_id", "ends_at"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    employee_id = sa.Column(sa.Uuid, nullable=False)
    starts_at = sa.Column(sa.DateTime, nullable=False)
    ends_at = sa.Column(sa.DateTime, nullable=False)
    revision = sa.Column(sa.Integer, nullable=False, default=1)
    cancelled_at = sa.Column(sa.DateTime)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


def cancel_future_shifts(db, org_id, employee_id):
    now = utcnow_naive()
    db.query(Shift).filter(
        Shift.organization_id == org_id,
        Shift.employee_id == employee_id,
        Shift.starts_at > now,
        Shift.cancelled_at.is_(None),
    ).update(
        {Shift.cancelled_at: now, Shift.revision: Shift.revision + 1},
        synchronize_session=False,
    )


class ShiftTemplate(Base):
    __tablename__ = "work_shift_templates"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_shift_tpl_employee",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "start_minute >= 0 AND start_minute <= 1439", name="ck_shift_tpl_start_min"
        ),
        sa.CheckConstraint(
            "duration_minutes >= 15 AND duration_minutes <= 720",
            name="ck_shift_tpl_dur",
        ),
        sa.Index("ix_shift_tpl_org_emp", "organization_id", "employee_id"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    employee_id = sa.Column(sa.Uuid, nullable=False)
    title = sa.Column(sa.String(120), nullable=False)
    weekdays = sa.Column(
        sa.String(20), nullable=False
    )  # Comma-separated 0..6 (Mon..Sun)
    start_minute = sa.Column(sa.Integer, nullable=False)
    duration_minutes = sa.Column(sa.Integer, nullable=False)
    timezone_name = sa.Column(
        sa.String(64), nullable=False, default="UTC", server_default="UTC"
    )
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
