"""Internal organization announcements, pinning, targeting, and read acknowledgments."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive

ANNOUNCEMENT_PRIORITIES = ("normal", "important", "urgent")
ANNOUNCEMENT_AUDIENCES = ("all", "staff", "employees")


class Announcement(Base):
    __tablename__ = "hr_announcements"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_ann_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"], ["users.id"], name="fk_ann_author", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_ann_org_id"),
        sa.CheckConstraint(
            "priority IN ('normal', 'important', 'urgent')", name="ck_ann_priority"
        ),
        sa.CheckConstraint(
            "audience IN ('all', 'staff', 'employees')", name="ck_ann_audience"
        ),
        sa.Index("ix_ann_org_pinned", "organization_id", "pinned", "created_at"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    author_user_id = sa.Column(sa.Uuid, nullable=True)
    title = sa.Column(sa.String(160), nullable=False)
    body = sa.Column(sa.Text, nullable=False)
    priority = sa.Column(
        sa.String(16), nullable=False, default="normal", server_default="normal"
    )
    audience = sa.Column(
        sa.String(16), nullable=False, default="all", server_default="all"
    )
    department = sa.Column(sa.String(100), nullable=True)
    pinned = sa.Column(
        sa.Boolean, nullable=False, default=False, server_default=sa.false()
    )
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class AnnouncementRead(Base):
    __tablename__ = "hr_announcement_reads"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "announcement_id"],
            ["hr_announcements.organization_id", "hr_announcements.id"],
            name="fk_ann_read_ann",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_ann_read_user", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("announcement_id", "user_id", name="uq_ann_read_user"),
        sa.Index("ix_ann_read_org_user", "organization_id", "user_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    announcement_id = sa.Column(sa.Uuid, nullable=False)
    user_id = sa.Column(sa.Uuid, nullable=False)
    read_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_dept_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "parent_id"],
            ["departments.organization_id", "departments.id"],
            name="fk_dept_parent",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "manager_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_dept_manager",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_dept_org_id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_dept_org_name"),
        sa.Index("ix_dept_org_parent", "organization_id", "parent_id"),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    name = sa.Column(sa.String(100), nullable=False)
    code = sa.Column(sa.String(24), nullable=True)
    description = sa.Column(sa.String(400), nullable=True)
    parent_id = sa.Column(sa.Uuid, nullable=True)
    manager_employee_id = sa.Column(sa.Uuid, nullable=True)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
