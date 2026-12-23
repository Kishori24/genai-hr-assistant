"""Meeting reminders, consented transcripts, minutes, action items, and OAuth provider connections."""

import sqlalchemy as sa
from alembic import op

revision = "5c03b4c5d6e7"
down_revision = "4bf2a3b4c5d6"
branch_labels = depends_on = None

_SYNC_CHECK = "sync_status IN ('local_only', 'synced', 'failed', 'not_configured')"
_REMINDER_STATUS_CHECK = "status IN ('scheduled', 'sent', 'dismissed', 'cancelled')"
_ACTION_STATUS_CHECK = "status IN ('open', 'in_progress', 'completed')"
_PROVIDER_CHECK = "provider IN ('google_calendar', 'google_meet', 'outlook', 'microsoft_teams', 'zoom')"
_PROVIDER_STATUS_CHECK = "status IN ('disconnected', 'connected', 'error')"


def upgrade():
    with op.batch_alter_table("hr_meetings") as batch_op:
        batch_op.add_column(
            sa.Column("external_provider", sa.String(32), nullable=True)
        )
        batch_op.add_column(
            sa.Column("external_event_id", sa.String(255), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "sync_status",
                sa.String(24),
                nullable=False,
                server_default="local_only",
            )
        )
        batch_op.add_column(sa.Column("sync_error", sa.String(500), nullable=True))
        batch_op.create_check_constraint("ck_hr_meetings_sync_status", _SYNC_CHECK)

    op.create_table(
        "hr_meeting_reminders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_employee_id", sa.Uuid(), nullable=False),
        sa.Column("minutes_before", sa.Integer(), nullable=False),
        sa.Column("remind_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="scheduled"),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "meeting_id"],
            ["hr_meetings.organization_id", "hr_meetings.id"],
            name="fk_hr_meeting_reminders_meeting",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "recipient_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_reminders_employee",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "meeting_id",
            "recipient_employee_id",
            "minutes_before",
            name="uq_hr_meeting_reminder_slot",
        ),
        sa.CheckConstraint(
            "minutes_before BETWEEN 5 AND 10080", name="ck_hr_meeting_reminder_minutes"
        ),
        sa.CheckConstraint(
            _REMINDER_STATUS_CHECK, name="ck_hr_meeting_reminder_status"
        ),
    )
    op.create_index(
        "ix_hr_meeting_reminders_due",
        "hr_meeting_reminders",
        ["organization_id", "recipient_employee_id", "status", "remind_at"],
    )

    op.create_table(
        "hr_meeting_transcripts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column(
            "consent_confirmed", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("consent_note", sa.String(300), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("recorded_by_employee_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "meeting_id"],
            ["hr_meetings.organization_id", "hr_meetings.id"],
            name="fk_hr_meeting_transcripts_meeting",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "recorded_by_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_transcripts_employee",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("meeting_id", name="uq_hr_meeting_transcript_meeting"),
        sa.CheckConstraint(
            "consent_confirmed = true", name="ck_hr_meeting_transcript_consent"
        ),
    )

    op.create_table(
        "hr_meeting_minutes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("decisions", sa.Text(), nullable=True),
        sa.Column("generated_by", sa.String(16), nullable=False),
        sa.Column("source_model", sa.String(80), nullable=True),
        sa.Column("created_by_employee_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "meeting_id"],
            ["hr_meetings.organization_id", "hr_meetings.id"],
            name="fk_hr_meeting_minutes_meeting",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "created_by_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_minutes_employee",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("meeting_id", name="uq_hr_meeting_minutes_meeting"),
        sa.CheckConstraint(
            "generated_by IN ('ai', 'manual')", name="ck_hr_meeting_minutes_source"
        ),
    )

    op.create_table(
        "hr_meeting_action_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("meeting_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("assignee_employee_id", sa.Uuid(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_employee_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "meeting_id"],
            ["hr_meetings.organization_id", "hr_meetings.id"],
            name="fk_hr_meeting_actions_meeting",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "assignee_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_actions_assignee",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "created_by_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_actions_creator",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(_ACTION_STATUS_CHECK, name="ck_hr_meeting_action_status"),
        sa.CheckConstraint("revision >= 1", name="ck_hr_meeting_action_revision"),
    )
    op.create_index(
        "ix_hr_meeting_actions_org_meeting",
        "hr_meeting_action_items",
        ["organization_id", "meeting_id"],
    )
    op.create_index(
        "ix_hr_meeting_actions_assignee",
        "hr_meeting_action_items",
        ["organization_id", "assignee_employee_id", "status"],
    )

    op.create_table(
        "meeting_provider_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column(
            "status", sa.String(24), nullable=False, server_default="disconnected"
        ),
        sa.Column("account_email", sa.String(255), nullable=True),
        sa.Column("access_token_encrypted", sa.Text(), nullable=True),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(), nullable=True),
        sa.Column("scopes", sa.String(500), nullable=True),
        sa.Column("oauth_state_hash", sa.String(128), nullable=True),
        sa.Column("oauth_state_expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_mtg_prov_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_mtg_prov_user", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "organization_id",
            "user_id",
            "provider",
            name="uq_mtg_prov_org_user_provider",
        ),
        sa.CheckConstraint(_PROVIDER_CHECK, name="ck_mtg_prov_name"),
        sa.CheckConstraint(_PROVIDER_STATUS_CHECK, name="ck_mtg_prov_status"),
    )


def downgrade():
    op.drop_table("meeting_provider_connections")
    op.drop_table("hr_meeting_action_items")
    op.drop_table("hr_meeting_minutes")
    op.drop_table("hr_meeting_transcripts")
    op.drop_table("hr_meeting_reminders")
    with op.batch_alter_table("hr_meetings") as batch_op:
        batch_op.drop_constraint("ck_hr_meetings_sync_status", type_="check")
        batch_op.drop_column("sync_error")
        batch_op.drop_column("sync_status")
        batch_op.drop_column("external_event_id")
        batch_op.drop_column("external_provider")
