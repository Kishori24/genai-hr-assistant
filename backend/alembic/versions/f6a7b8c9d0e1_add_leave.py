"""Organization leave policies and requests."""

import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "leave_policies",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("year", sa.Integer(), primary_key=True),
        sa.Column("allowance", sa.Integer(), nullable=False),
        sa.Column("holidays", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("allowance BETWEEN 0 AND 366", name="ck_leave_allowance"),
    )
    op.create_table(
        "leave_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_leave_balance",
        "leave_requests",
        ["organization_id", "year", "user_id", "status"],
    )
    op.create_index(
        "ix_leave_queue", "leave_requests", ["organization_id", "status", "created_at"]
    )


def downgrade():
    op.drop_table("leave_requests")
    op.drop_table("leave_policies")
