"""Private, human-approved employment offers."""

import sqlalchemy as sa
from alembic import op

revision = "ab14a5b6c7d8"
down_revision = "fa03f4a5b6c7"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "job_offers",
        sa.Column("application_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column(
            "author_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("terms", sa.Text(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("respond_by", sa.Date(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["job_applications.organization_id", "job_applications.id"],
            name="fk_offer_application",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('review','issued','accepted','declined','returned','withdrawn')",
            name="ck_offer_status",
        ),
        sa.CheckConstraint(
            "revision > 0 AND starts_on > respond_by", name="ck_offer_dates"
        ),
    )
    op.create_index("ix_offer_org_state", "job_offers", ["organization_id", "status"])


def downgrade():
    op.drop_table("job_offers")
