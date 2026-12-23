"""Employee onboarding checklists and task tracking (Phase 3 completion)."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive

ONBOARDING_OWNER_ROLES = ("hr", "employee", "manager")
ONBOARDING_TASK_STATUSES = ("open", "in_progress", "completed")


class OnboardingPlan(Base):
    __tablename__ = "onboarding_plans"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_onb_plan_employee",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_onb_plan_org_id"),
        sa.CheckConstraint(
            "status IN ('active', 'completed')", name="ck_onb_plan_status"
        ),
        sa.Index("ix_onb_plan_org_emp", "organization_id", "employee_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    employee_id = sa.Column(sa.Uuid, nullable=False)
    title = sa.Column(sa.String(160), nullable=False)
    start_date = sa.Column(sa.Date, nullable=True)
    status = sa.Column(
        sa.String(24), nullable=False, default="active", server_default="active"
    )
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class OnboardingTask(Base):
    __tablename__ = "onboarding_tasks"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "plan_id"],
            ["onboarding_plans.organization_id", "onboarding_plans.id"],
            name="fk_onb_task_plan",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "owner_role IN ('hr', 'employee', 'manager')", name="ck_onb_task_owner"
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'completed')", name="ck_onb_task_status"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_onb_task_rev"),
        sa.Index("ix_onb_task_plan", "organization_id", "plan_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    plan_id = sa.Column(sa.Uuid, nullable=False)
    title = sa.Column(sa.String(200), nullable=False)
    owner_role = sa.Column(
        sa.String(24), nullable=False, default="hr", server_default="hr"
    )
    status = sa.Column(
        sa.String(24), nullable=False, default="open", server_default="open"
    )
    due_date = sa.Column(sa.Date, nullable=True)
    revision = sa.Column(sa.Integer, nullable=False, default=1, server_default="1")
    completed_at = sa.Column(sa.DateTime, nullable=True)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
