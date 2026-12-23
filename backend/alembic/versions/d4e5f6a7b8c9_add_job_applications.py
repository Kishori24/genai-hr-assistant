"""add tenant-scoped job applications table

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-19 23:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "uq_job_requisitions_org_id",
        "job_requisitions",
        ["organization_id", "id"],
        unique=True,
    )
    op.create_table(
        "job_applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("job_requisition_id", sa.Uuid(), nullable=False),
        sa.Column("applicant_user_id", sa.Uuid(), nullable=True),
        sa.Column("applicant_full_name", sa.String(length=255), nullable=False),
        sa.Column("applicant_email", sa.String(length=255), nullable=False),
        sa.Column("skills", sa.JSON(), nullable=False),
        sa.Column("experience_years", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("education", sa.String(length=255), nullable=True),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("cover_note", sa.Text(), nullable=True),
        sa.Column(
            "consent_given", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "consent_version", sa.String(length=32), nullable=False, server_default="v1"
        ),
        sa.Column("shared_fields", sa.JSON(), nullable=False),
        sa.Column("consented_at", sa.DateTime(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="applied"
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status_updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('applied', 'screening', 'shortlist_review')",
            name="ck_job_applications_status",
        ),
        sa.CheckConstraint(
            "experience_years >= 0 AND experience_years <= 100",
            name="ck_job_applications_exp_years",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_job_applications_revision"),
        sa.ForeignKeyConstraint(
            ["applicant_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "job_requisition_id"],
            ["job_requisitions.organization_id", "job_requisitions.id"],
            name="fk_job_applications_org_job",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["status_updated_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "job_requisition_id",
            "applicant_user_id",
            name="uq_job_applications_job_user",
        ),
    )
    op.create_index(
        op.f("ix_job_applications_organization_id"),
        "job_applications",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_applications_job_requisition_id"),
        "job_applications",
        ["job_requisition_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_applications_applicant_user_id"),
        "job_applications",
        ["applicant_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_applications_status"), "job_applications", ["status"], unique=False
    )
    op.create_index(
        op.f("ix_job_applications_created_at"),
        "job_applications",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_job_applications_created_at"), table_name="job_applications")
    op.drop_index(op.f("ix_job_applications_status"), table_name="job_applications")
    op.drop_index(
        op.f("ix_job_applications_applicant_user_id"), table_name="job_applications"
    )
    op.drop_index(
        op.f("ix_job_applications_job_requisition_id"), table_name="job_applications"
    )
    op.drop_index(
        op.f("ix_job_applications_organization_id"), table_name="job_applications"
    )
    op.drop_table("job_applications")
    op.drop_index("uq_job_requisitions_org_id", table_name="job_requisitions")
