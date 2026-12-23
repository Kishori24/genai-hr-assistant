"""Staff scheduling and employee shifts."""

import sqlalchemy as sa
from alembic import op

revision = "3ae1f2a3b4c5"
down_revision = "29d0e1f2a3b4"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "work_shifts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("ends_at", sa.DateTime(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_shift_employee",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("ends_at > starts_at", name="ck_shift_interval"),
    )
    op.create_index(
        "ix_shift_employee",
        "work_shifts",
        ["organization_id", "employee_id", "starts_at"],
    )
    op.create_index("ix_shift_schedule", "work_shifts", ["organization_id", "ends_at"])


def downgrade():
    op.drop_table("work_shifts")
