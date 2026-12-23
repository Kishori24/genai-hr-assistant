"""Monthly compensation statement review."""

import sqlalchemy as sa
from alembic import op

revision = "ef58e9fa0b1c"
down_revision = "de47d8e9fa0b"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "pay_statements",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("organization_id", sa.Uuid, nullable=False),
        sa.Column("employee_id", sa.Uuid, nullable=False),
        sa.Column("recipient_id", sa.Uuid, nullable=False),
        sa.Column("author_id", sa.Uuid, nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("history", sa.JSON, nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id", "employee_id", "period", name="uq_pay_period"
        ),
    )


def downgrade():
    op.drop_table("pay_statements")
