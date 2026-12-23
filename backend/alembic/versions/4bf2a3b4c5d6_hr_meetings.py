"""HR meetings and participant assignments."""

import sqlalchemy as sa
from alembic import op

revision = "4bf2a3b4c5d6"
down_revision = "3ae1f2a3b4c5"
branch_labels = depends_on = None

_TYPE_CHECK = (
    "meeting_type IN ('hr_meeting', 'one_on_one', 'induction', "
    "'team_meeting', 'performance_review', 'exit_interview')"
)


def upgrade():
    op.create_table(
        "hr_meetings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_employee_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(140), nullable=False),
        sa.Column("meeting_type", sa.String(24), nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("ends_at", sa.DateTime(), nullable=False),
        sa.Column("location_or_link", sa.String(500), nullable=True),
        sa.Column("agenda", sa.String(1500), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "organizer_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meetings_organizer",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_hr_meetings_org_id"),
        sa.CheckConstraint(_TYPE_CHECK, name="ck_hr_meetings_type"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_hr_meetings_interval"),
        sa.CheckConstraint("revision >= 1", name="ck_hr_meetings_revision"),
    )
    op.create_index(
        "ix_hr_meetings_org_ends", "hr_meetings", ["organization_id", "ends_at"]
    )
    op.create_index(
        "ix_hr_meetings_org_organizer",
        "hr_meetings",
        ["organization_id", "organizer_employee_id"],
    )

    op.create_table(
        "hr_meeting_participants",
        sa.Column("meeting_id", sa.Uuid(), primary_key=True),
        sa.Column("employee_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "meeting_id"],
            ["hr_meetings.organization_id", "hr_meetings.id"],
            name="fk_hr_meeting_participants_meeting",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_participants_employee",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_hr_meeting_participants_emp",
        "hr_meeting_participants",
        ["organization_id", "employee_id", "meeting_id"],
    )


def downgrade():
    op.drop_table("hr_meeting_participants")
    op.drop_table("hr_meetings")
