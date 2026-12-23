"""Employee policy library and private help requests."""

import sqlalchemy as sa
from alembic import op

revision = "18c9d0e1f2a3"
down_revision = "07b8c9d0e1f2"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "policy_articles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(160), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "organization_id", "slug", "version", name="uq_policy_version"
        ),
    )
    op.create_table(
        "help_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("answered_at", sa.DateTime()),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_help_member",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_help_member", "help_requests", ["organization_id", "user_id", "created_at"]
    )


def downgrade():
    op.drop_table("help_requests")
    op.drop_table("policy_articles")
