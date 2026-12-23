"""Tenant-bound direct reporting relationships."""

import sqlalchemy as sa
from alembic import op

revision = "29d0e1f2a3b4"
down_revision = "18c9d0e1f2a3"
branch_labels = depends_on = None


def upgrade():
    op.create_index(
        "uq_employee_org_id", "employees", ["organization_id", "id"], unique=True
    )
    op.create_table(
        "reporting_lines",
        sa.Column("organization_id", sa.Uuid(), primary_key=True),
        sa.Column("employee_id", sa.Uuid(), primary_key=True),
        sa.Column("manager_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
            name="fk_reporting_employee",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "manager_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
            name="fk_reporting_manager",
        ),
        sa.CheckConstraint("employee_id <> manager_id", name="ck_distinct_manager"),
    )
    op.create_index(
        "ix_manager_team", "reporting_lines", ["organization_id", "manager_id"]
    )


def downgrade():
    op.drop_table("reporting_lines")
    op.drop_index("uq_employee_org_id", table_name="employees")
