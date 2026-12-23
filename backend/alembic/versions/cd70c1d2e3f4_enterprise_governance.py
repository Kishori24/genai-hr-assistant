"""Enterprise governance retention policy table."""

import sqlalchemy as sa
from alembic import op

revision = "cd70c1d2e3f4"
down_revision = "bc69b0c1d2e3"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "org_retention_policies",
        sa.Column("organization_id", sa.Uuid(), primary_key=True),
        sa.Column("audit_log_days", sa.Integer(), nullable=False, server_default="365"),
        sa.Column(
            "meeting_transcript_days",
            sa.Integer(),
            nullable=False,
            server_default="180",
        ),
        sa.Column(
            "grievance_closed_days", sa.Integer(), nullable=False, server_default="730"
        ),
        sa.Column(
            "onboarding_completed_days",
            sa.Integer(),
            nullable=False,
            server_default="365",
        ),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_ret_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_ret_user",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "audit_log_days >= 30 AND audit_log_days <= 3650", name="ck_ret_audit_days"
        ),
        sa.CheckConstraint(
            "meeting_transcript_days >= 7 AND meeting_transcript_days <= 3650",
            name="ck_ret_transcript_days",
        ),
        sa.CheckConstraint(
            "grievance_closed_days >= 30 AND grievance_closed_days <= 3650",
            name="ck_ret_grievance_days",
        ),
        sa.CheckConstraint(
            "onboarding_completed_days >= 30 AND onboarding_completed_days <= 3650",
            name="ck_ret_onboarding_days",
        ),
    )


def downgrade():
    op.drop_table("org_retention_policies")
