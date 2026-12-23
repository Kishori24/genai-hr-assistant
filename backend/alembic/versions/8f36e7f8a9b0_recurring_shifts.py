"""Recurring shift roster templates table."""

import sqlalchemy as sa
from alembic import op

revision = "8f36e7f8a9b0"
down_revision = "7e25d6e7f8a9"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "work_shift_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("weekdays", sa.String(20), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("timezone_name", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_shift_tpl_org_emp",
        "work_shift_templates",
        ["organization_id", "employee_id"],
    )


def downgrade():
    op.drop_table("work_shift_templates")
