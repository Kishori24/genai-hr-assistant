"""Employee work and review history."""

import sqlalchemy as sa
from alembic import op

revision = "de47d8e9fa0b"
down_revision = "cd36c7d8e9fa"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "employee_assignments",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("organization_id", sa.Uuid, nullable=False),
        sa.Column("employee_id", sa.Uuid, nullable=False),
        sa.Column("recipient_id", sa.Uuid, nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("instructions", sa.Text, nullable=False),
        sa.Column("due", sa.Date, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("history", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_assignment_queue",
        "employee_assignments",
        ["organization_id", "status", "employee_id"],
    )


def downgrade():
    op.drop_table("employee_assignments")
