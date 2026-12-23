"""Optional two-person policy review and UTC publication windows."""

import sqlalchemy as sa
from alembic import op

revision = "de81d2e3f4a5"
down_revision = "cd70c1d2e3f4"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "organizations",
        sa.Column(
            "policy_review_required", sa.Boolean(), nullable=False, server_default="0"
        ),
    )
    op.add_column("policy_articles", sa.Column("effective_on", sa.Date()))
    op.add_column("policy_articles", sa.Column("expires_on", sa.Date()))
    op.create_table(
        "policy_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_policy_proposals_organization_id", "policy_proposals", ["organization_id"]
    )


def downgrade():
    op.drop_table("policy_proposals")
    op.drop_column("policy_articles", "expires_on")
    op.drop_column("policy_articles", "effective_on")
    op.drop_column("organizations", "policy_review_required")
