"""Employee onboarding checklists and tasks tables."""

import sqlalchemy as sa
from alembic import op

revision = "9a47f8a9b0c1"
down_revision = "8f36e7f8a9b0"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "onboarding_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_onb_plan_org_emp", "onboarding_plans", ["organization_id", "employee_id"]
    )

    op.create_table(
        "onboarding_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("owner_role", sa.String(24), nullable=False, server_default="hr"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_onb_task_plan", "onboarding_tasks", ["organization_id", "plan_id"]
    )


def downgrade():
    op.drop_table("onboarding_tasks")
    op.drop_table("onboarding_plans")
