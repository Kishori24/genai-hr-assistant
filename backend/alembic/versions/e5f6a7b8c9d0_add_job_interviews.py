"""Add tenant interviews and human scorecards after job applications."""

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_job_applications_org_id",
        "job_applications",
        ["organization_id", "id"],
        unique=True,
    )
    op.create_table(
        "job_interviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("interviewer_user_id", sa.Uuid(), nullable=True),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("meeting_details", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["job_applications.organization_id", "job_applications.id"],
            name="fk_job_interviews_org_application",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "interviewer_user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_job_interviews_org_interviewer",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_job_interviews_org_id"),
        sa.CheckConstraint(
            "status IN ('scheduled', 'cancelled', 'completed')",
            name="ck_job_interviews_status",
        ),
        sa.CheckConstraint(
            "status <> 'scheduled' OR interviewer_user_id IS NOT NULL",
            name="ck_job_interviews_assigned",
        ),
        sa.CheckConstraint(
            "duration_minutes BETWEEN 15 AND 180", name="ck_job_interviews_duration"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_job_interviews_revision"),
    )
    op.create_index(
        "uq_job_interviews_active",
        "job_interviews",
        ["application_id"],
        unique=True,
        sqlite_where=sa.text("status = 'scheduled'"),
        postgresql_where=sa.text("status = 'scheduled'"),
    )
    op.create_index(
        "ix_job_interviews_application",
        "job_interviews",
        ["application_id", "created_at"],
    )
    op.create_index(
        "ix_job_interviews_schedule", "job_interviews", ["status", "starts_at"]
    )
    op.create_index(
        "ix_job_interviews_interviewer", "job_interviews", ["interviewer_user_id"]
    )
    op.create_table(
        "interview_scorecards",
        sa.Column("interview_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("role_skills", sa.Integer(), nullable=False),
        sa.Column("role_skills_evidence", sa.String(1500), nullable=False),
        sa.Column("problem_solving", sa.Integer(), nullable=False),
        sa.Column("problem_solving_evidence", sa.String(1500), nullable=False),
        sa.Column("communication", sa.Integer(), nullable=False),
        sa.Column("communication_evidence", sa.String(1500), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["job_interviews.organization_id", "job_interviews.id"],
            name="fk_scorecards_org_interview",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("role_skills BETWEEN 1 AND 5", name="ck_scorecards_skills"),
        sa.CheckConstraint(
            "problem_solving BETWEEN 1 AND 5", name="ck_scorecards_solving"
        ),
        sa.CheckConstraint(
            "communication BETWEEN 1 AND 5", name="ck_scorecards_communication"
        ),
    )


def downgrade() -> None:
    op.drop_table("interview_scorecards")
    op.drop_table("job_interviews")
    op.drop_index("uq_job_applications_org_id", table_name="job_applications")
