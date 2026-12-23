"""Internal announcements, read acknowledgments, and departments hierarchy."""

import sqlalchemy as sa
from alembic import op

revision = "ab58a9b0c1d2"
down_revision = "9a47f8a9b0c1"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "hr_announcements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("priority", sa.String(16), nullable=False, server_default="normal"),
        sa.Column("audience", sa.String(16), nullable=False, server_default="all"),
        sa.Column("department", sa.String(100), nullable=True),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_ann_org_pinned",
        "hr_announcements",
        ["organization_id", "pinned", "created_at"],
    )

    op.create_table(
        "hr_announcement_reads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("announcement_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_ann_read_org_user", "hr_announcement_reads", ["organization_id", "user_id"]
    )

    op.create_table(
        "departments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("code", sa.String(24), nullable=True),
        sa.Column("description", sa.String(400), nullable=True),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("manager_employee_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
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
    )
    op.create_index(
        "ix_dept_org_parent", "departments", ["organization_id", "parent_id"]
    )


def downgrade():
    op.drop_table("departments")
    op.drop_table("hr_announcement_reads")
    op.drop_table("hr_announcements")
