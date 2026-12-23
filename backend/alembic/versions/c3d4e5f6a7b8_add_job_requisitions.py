"""add tenant-scoped job requisitions table

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-19 23:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "job_requisitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("department", sa.String(length=100), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("skills", sa.JSON(), nullable=False),
        sa.Column("headcount", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("location", sa.String(length=160), nullable=False),
        sa.Column("employment_type", sa.String(length=32), nullable=False),
        sa.Column("experience_level", sa.String(length=32), nullable=False),
        sa.Column("experience_min_years", sa.Integer(), nullable=True),
        sa.Column("experience_max_years", sa.Integer(), nullable=True),
        sa.Column("salary_min", sa.Integer(), nullable=True),
        sa.Column("salary_max", sa.Integer(), nullable=True),
        sa.Column("salary_currency", sa.String(length=3), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("submitted_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("published_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("closed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_approval', 'changes_requested', 'approved', 'published', 'closed')",
            name="ck_job_requisitions_status",
        ),
        sa.CheckConstraint(
            "employment_type IN ('full_time', 'part_time', 'contract', 'internship', 'temporary')",
            name="ck_job_requisitions_employment_type",
        ),
        sa.CheckConstraint(
            "experience_level IN ('entry', 'mid', 'senior', 'lead', 'executive')",
            name="ck_job_requisitions_experience_level",
        ),
        sa.CheckConstraint(
            "headcount >= 1 AND headcount <= 500", name="ck_job_requisitions_headcount"
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR (experience_min_years >= 0 AND experience_min_years <= 60)",
            name="ck_job_requisitions_exp_min",
        ),
        sa.CheckConstraint(
            "experience_max_years IS NULL OR (experience_max_years >= 0 AND experience_max_years <= 60)",
            name="ck_job_requisitions_exp_max",
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL OR experience_max_years >= experience_min_years",
            name="ck_job_requisitions_exp_range",
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_min >= 0",
            name="ck_job_requisitions_salary_min",
        ),
        sa.CheckConstraint(
            "salary_max IS NULL OR salary_max >= 0",
            name="ck_job_requisitions_salary_max",
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_max >= salary_min",
            name="ck_job_requisitions_salary_range",
        ),
        sa.CheckConstraint(
            "(salary_min IS NULL AND salary_max IS NULL AND salary_currency IS NULL) "
            "OR ((salary_min IS NOT NULL OR salary_max IS NOT NULL) AND salary_currency IS NOT NULL)",
            name="ck_job_requisitions_salary_currency_pair",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_job_requisitions_revision"),
        sa.ForeignKeyConstraint(
            ["closed_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["submitted_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "slug", name="uq_job_requisitions_org_slug"
        ),
    )
    op.create_index(
        op.f("ix_job_requisitions_organization_id"),
        "job_requisitions",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_requisitions_slug"), "job_requisitions", ["slug"], unique=False
    )
    op.create_index(
        op.f("ix_job_requisitions_status"), "job_requisitions", ["status"], unique=False
    )
    op.create_index(
        op.f("ix_job_requisitions_created_by_user_id"),
        "job_requisitions",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_requisitions_published_at"),
        "job_requisitions",
        ["published_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_job_requisitions_published_at"), table_name="job_requisitions"
    )
    op.drop_index(
        op.f("ix_job_requisitions_created_by_user_id"), table_name="job_requisitions"
    )
    op.drop_index(op.f("ix_job_requisitions_status"), table_name="job_requisitions")
    op.drop_index(op.f("ix_job_requisitions_slug"), table_name="job_requisitions")
    op.drop_index(
        op.f("ix_job_requisitions_organization_id"), table_name="job_requisitions"
    )
    op.drop_table("job_requisitions")
