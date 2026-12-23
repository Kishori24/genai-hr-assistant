"""Confidential HR grievances and private case message threads."""

import sqlalchemy as sa
from alembic import op

revision = "6d14c5d6e7f8"
down_revision = "5c03b4c5d6e7"
branch_labels = depends_on = None

_CAT_CHECK = (
    "category IN ('harassment', 'discrimination', 'ethics', 'workplace_safety', "
    "'compensation', 'manager_conduct', 'policy_violation', 'other')"
)
_SEV_CHECK = "severity IN ('low', 'medium', 'high', 'critical')"
_STATUS_CHECK = "status IN ('submitted', 'under_review', 'resolved', 'closed')"


def upgrade():
    op.create_table(
        "hr_grievances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("case_number", sa.String(20), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(24), nullable=False, server_default="submitted"),
        sa.Column("subject", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "is_anonymous", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("reporter_user_id", sa.Uuid(), nullable=True),
        sa.Column("tracking_token_hash", sa.String(128), nullable=True),
        sa.Column("assigned_hr_user_id", sa.Uuid(), nullable=True),
        sa.Column("internal_notes", sa.Text(), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_grievance_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["users.id"],
            name="fk_grievance_reporter",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_hr_user_id"],
            ["users.id"],
            name="fk_grievance_assignee",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_grievance_org_id"),
        sa.UniqueConstraint(
            "organization_id", "case_number", name="uq_grievance_case_number"
        ),
        sa.CheckConstraint(_CAT_CHECK, name="ck_grievance_category"),
        sa.CheckConstraint(_SEV_CHECK, name="ck_grievance_severity"),
        sa.CheckConstraint(_STATUS_CHECK, name="ck_grievance_status"),
        sa.CheckConstraint("revision >= 1", name="ck_grievance_revision"),
        sa.CheckConstraint(
            "(is_anonymous = false) OR (reporter_user_id IS NULL)",
            name="ck_grievance_anonymous_unlinked",
        ),
    )
    op.create_index(
        "ix_grievance_org_status",
        "hr_grievances",
        ["organization_id", "status", "created_at"],
    )
    op.create_index(
        "ix_grievance_org_reporter",
        "hr_grievances",
        ["organization_id", "reporter_user_id"],
    )

    op.create_table(
        "hr_grievance_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("grievance_id", sa.Uuid(), nullable=False),
        sa.Column("sender_role", sa.String(16), nullable=False),
        sa.Column("sender_user_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "grievance_id"],
            ["hr_grievances.organization_id", "hr_grievances.id"],
            name="fk_grievance_msg_case",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sender_user_id"],
            ["users.id"],
            name="fk_grievance_msg_sender",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "sender_role IN ('reporter', 'hr')", name="ck_grievance_msg_role"
        ),
    )
    op.create_index(
        "ix_grievance_msg_case",
        "hr_grievance_messages",
        ["organization_id", "grievance_id", "created_at"],
    )


def downgrade():
    op.drop_table("hr_grievance_messages")
    op.drop_table("hr_grievances")
