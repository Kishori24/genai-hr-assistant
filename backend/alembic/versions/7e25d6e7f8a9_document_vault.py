"""Secure server-side HR document vault metadata table."""

import sqlalchemy as sa
from alembic import op

revision = "7e25d6e7f8a9"
down_revision = "6d14c5d6e7f8"
branch_labels = depends_on = None

_CAT_CHECK = (
    "category IN ('contract', 'offer_letter', 'policy', 'identity', "
    "'payroll', 'performance', 'onboarding', 'other')"
)
_VIS_CHECK = "visibility IN ('hr_only', 'employee_self', 'all_employees')"


def upgrade():
    op.create_table(
        "hr_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("owner_employee_id", sa.Uuid(), nullable=True),
        sa.Column("uploaded_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="other"),
        sa.Column(
            "visibility", sa.String(24), nullable=False, server_default="hr_only"
        ),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(160), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_hrdoc_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["users.id"],
            name="fk_hrdoc_uploader",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "owner_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hrdoc_employee",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id", "storage_key", name="uq_hrdoc_storage_key"
        ),
        sa.CheckConstraint(_CAT_CHECK, name="ck_hrdoc_category"),
        sa.CheckConstraint(_VIS_CHECK, name="ck_hrdoc_visibility"),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760", name="ck_hrdoc_size"
        ),
        sa.CheckConstraint(
            "(visibility != 'employee_self') OR (owner_employee_id IS NOT NULL)",
            name="ck_hrdoc_self_owner",
        ),
    )
    op.create_index(
        "ix_hrdoc_org_vis",
        "hr_documents",
        ["organization_id", "visibility", "created_at"],
    )
    op.create_index(
        "ix_hrdoc_org_owner", "hr_documents", ["organization_id", "owner_employee_id"]
    )


def downgrade():
    op.drop_table("hr_documents")
