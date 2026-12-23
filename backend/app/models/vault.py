"""Secure tenant-isolated HR document vault metadata."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base
from sqlalchemy.orm import deferred

from .organization import utcnow_naive

DOC_CATEGORIES = (
    "contract",
    "offer_letter",
    "policy",
    "identity",
    "payroll",
    "performance",
    "onboarding",
    "other",
)
DOC_VISIBILITIES = ("hr_only", "employee_self", "all_employees")

_CAT_CHECK = "category IN (" + ", ".join(f"'{c}'" for c in DOC_CATEGORIES) + ")"
_VIS_CHECK = "visibility IN (" + ", ".join(f"'{v}'" for v in DOC_VISIBILITIES) + ")"


class HrDocument(Base):
    __tablename__ = "hr_documents"
    __table_args__ = (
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
        sa.Index("ix_hrdoc_org_vis", "organization_id", "visibility", "created_at"),
        sa.Index("ix_hrdoc_org_owner", "organization_id", "owner_employee_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    owner_employee_id = sa.Column(sa.Uuid, nullable=True)
    uploaded_by_user_id = sa.Column(sa.Uuid, nullable=True)
    title = sa.Column(sa.String(160), nullable=False)
    category = sa.Column(
        sa.String(32), nullable=False, default="other", server_default="other"
    )
    visibility = sa.Column(
        sa.String(24), nullable=False, default="hr_only", server_default="hr_only"
    )
    original_filename = sa.Column(sa.String(255), nullable=False)
    storage_key = sa.Column(sa.String(160), nullable=False)
    # Keep large payloads out of directory listings and authorization queries.
    payload = deferred(sa.Column(sa.LargeBinary, nullable=True))
    mime_type = sa.Column(sa.String(100), nullable=False)
    size_bytes = sa.Column(sa.Integer, nullable=False)
    sha256_hash = sa.Column(sa.String(64), nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
