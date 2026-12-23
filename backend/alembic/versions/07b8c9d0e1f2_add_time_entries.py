"""Server clock records and human-reviewed timesheets."""

import sqlalchemy as sa
from alembic import op

revision = "07b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "time_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime()),
        sa.Column("proposed_start", sa.DateTime()),
        sa.Column("proposed_end", sa.DateTime()),
        sa.Column("correction", sa.String(500)),
        sa.Column("review_note", sa.String(500)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            ondelete="CASCADE",
            name="fk_time_member",
        ),
        sa.CheckConstraint(
            "status IN ('open','draft','pending','approved','returned','void')",
            name="ck_time_status",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_time_range"
        ),
        sa.CheckConstraint(
            "status = 'void' OR (status = 'open') = (ended_at IS NULL)",
            name="ck_time_open",
        ),
    )
    op.create_index(
        "uq_time_open",
        "time_entries",
        ["organization_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
        sqlite_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_time_history", "time_entries", ["organization_id", "user_id", "started_at"]
    )
    op.create_index(
        "ix_time_queue", "time_entries", ["organization_id", "status", "started_at"]
    )


def downgrade():
    op.drop_table("time_entries")
