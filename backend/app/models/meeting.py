"""HR meeting records, participants, reminders, transcripts, minutes, action items, and provider connections."""

from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive

MEETING_TYPES = (
    "hr_meeting",
    "one_on_one",
    "induction",
    "team_meeting",
    "performance_review",
    "exit_interview",
)
PRIVATE_MEETING_TYPES = frozenset(
    {"one_on_one", "performance_review", "exit_interview"}
)
MEETING_PROVIDERS = (
    "google_calendar",
    "google_meet",
    "outlook",
    "microsoft_teams",
    "zoom",
)
SYNC_STATUSES = ("local_only", "synced", "failed", "not_configured")
REMINDER_STATUSES = ("scheduled", "sent", "dismissed", "cancelled")
ACTION_STATUSES = ("open", "in_progress", "completed")
PROVIDER_STATUSES = ("disconnected", "connected", "error")

_TYPE_CHECK = "meeting_type IN (" + ", ".join(f"'{t}'" for t in MEETING_TYPES) + ")"
_SYNC_CHECK = "sync_status IN (" + ", ".join(f"'{s}'" for s in SYNC_STATUSES) + ")"
_PROVIDER_CHECK = "provider IN (" + ", ".join(f"'{p}'" for p in MEETING_PROVIDERS) + ")"
_REMINDER_STATUS_CHECK = (
    "status IN (" + ", ".join(f"'{s}'" for s in REMINDER_STATUSES) + ")"
)
_ACTION_STATUS_CHECK = (
    "status IN (" + ", ".join(f"'{s}'" for s in ACTION_STATUSES) + ")"
)
_PROVIDER_STATUS_CHECK = (
    "status IN (" + ", ".join(f"'{s}'" for s in PROVIDER_STATUSES) + ")"
)


class Meeting(Base):
    __tablename__ = "hr_meetings"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "organizer_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meetings_organizer",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_hr_meetings_org_id"),
        sa.CheckConstraint(_TYPE_CHECK, name="ck_hr_meetings_type"),
        sa.CheckConstraint(_SYNC_CHECK, name="ck_hr_meetings_sync_status"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_hr_meetings_interval"),
        sa.CheckConstraint("revision >= 1", name="ck_hr_meetings_revision"),
        sa.Index("ix_hr_meetings_org_ends", "organization_id", "ends_at"),
        sa.Index(
            "ix_hr_meetings_org_organizer", "organization_id", "organizer_employee_id"
        ),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    organizer_employee_id = sa.Column(sa.Uuid, nullable=False)
    title = sa.Column(sa.String(140), nullable=False)
    meeting_type = sa.Column(sa.String(24), nullable=False)
    starts_at = sa.Column(sa.DateTime, nullable=False)
    ends_at = sa.Column(sa.DateTime, nullable=False)
    location_or_link = sa.Column(sa.String(500), nullable=True)
    agenda = sa.Column(sa.String(1500), nullable=True)
    external_provider = sa.Column(sa.String(32), nullable=True)
    external_event_id = sa.Column(sa.String(255), nullable=True)
    sync_status = sa.Column(
        sa.String(24), nullable=False, default="local_only", server_default="local_only"
    )
    sync_error = sa.Column(sa.String(500), nullable=True)
    revision = sa.Column(sa.Integer, nullable=False, default=1, server_default="1")
    cancelled_at = sa.Column(sa.DateTime, nullable=True)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class MeetingParticipant(Base):
    __tablename__ = "hr_meeting_participants"
    __table_args__ = (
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
        sa.Index(
            "ix_hr_meeting_participants_emp",
            "organization_id",
            "employee_id",
            "meeting_id",
        ),
    )

    meeting_id = sa.Column(sa.Uuid, primary_key=True)
    employee_id = sa.Column(sa.Uuid, primary_key=True)
    organization_id = sa.Column(sa.Uuid, nullable=False)


class MeetingReminder(Base):
    __tablename__ = "hr_meeting_reminders"
    __table_args__ = (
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
        sa.Index(
            "ix_hr_meeting_reminders_due",
            "organization_id",
            "recipient_employee_id",
            "status",
            "remind_at",
        ),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    meeting_id = sa.Column(sa.Uuid, nullable=False)
    recipient_employee_id = sa.Column(sa.Uuid, nullable=False)
    minutes_before = sa.Column(sa.Integer, nullable=False)
    remind_at = sa.Column(sa.DateTime, nullable=False)
    status = sa.Column(
        sa.String(16), nullable=False, default="scheduled", server_default="scheduled"
    )
    sent_at = sa.Column(sa.DateTime, nullable=True)
    dismissed_at = sa.Column(sa.DateTime, nullable=True)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)


class MeetingTranscript(Base):
    __tablename__ = "hr_meeting_transcripts"
    __table_args__ = (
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

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    meeting_id = sa.Column(sa.Uuid, nullable=False)
    consent_confirmed = sa.Column(
        sa.Boolean, nullable=False, default=False, server_default=sa.false()
    )
    consent_note = sa.Column(sa.String(300), nullable=False)
    transcript_text = sa.Column(sa.Text, nullable=False)
    recorded_by_employee_id = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class MeetingMinutes(Base):
    __tablename__ = "hr_meeting_minutes"
    __table_args__ = (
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

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    meeting_id = sa.Column(sa.Uuid, nullable=False)
    summary = sa.Column(sa.Text, nullable=False)
    decisions = sa.Column(sa.Text, nullable=True)
    generated_by = sa.Column(sa.String(16), nullable=False, default="manual")
    source_model = sa.Column(sa.String(80), nullable=True)
    created_by_employee_id = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class MeetingActionItem(Base):
    __tablename__ = "hr_meeting_action_items"
    __table_args__ = (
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
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "created_by_employee_id"],
            ["employees.organization_id", "employees.id"],
            name="fk_hr_meeting_actions_creator",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(_ACTION_STATUS_CHECK, name="ck_hr_meeting_action_status"),
        sa.CheckConstraint("revision >= 1", name="ck_hr_meeting_action_revision"),
        sa.Index("ix_hr_meeting_actions_org_meeting", "organization_id", "meeting_id"),
        sa.Index(
            "ix_hr_meeting_actions_assignee",
            "organization_id",
            "assignee_employee_id",
            "status",
        ),
    )

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    meeting_id = sa.Column(sa.Uuid, nullable=False)
    title = sa.Column(sa.String(240), nullable=False)
    assignee_employee_id = sa.Column(sa.Uuid, nullable=True)
    due_date = sa.Column(sa.Date, nullable=True)
    status = sa.Column(
        sa.String(16), nullable=False, default="open", server_default="open"
    )
    completed_at = sa.Column(sa.DateTime, nullable=True)
    revision = sa.Column(sa.Integer, nullable=False, default=1, server_default="1")
    created_by_employee_id = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class MeetingProviderConnection(Base):
    __tablename__ = "meeting_provider_connections"
    __table_args__ = (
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

    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    user_id = sa.Column(sa.Uuid, nullable=False)
    provider = sa.Column(sa.String(32), nullable=False)
    status = sa.Column(
        sa.String(24),
        nullable=False,
        default="disconnected",
        server_default="disconnected",
    )
    account_email = sa.Column(sa.String(255), nullable=True)
    access_token_encrypted = sa.Column(sa.Text, nullable=True)
    refresh_token_encrypted = sa.Column(sa.Text, nullable=True)
    token_expires_at = sa.Column(sa.DateTime, nullable=True)
    scopes = sa.Column(sa.String(500), nullable=True)
    oauth_state_hash = sa.Column(sa.String(128), nullable=True)
    oauth_state_expires_at = sa.Column(sa.DateTime, nullable=True)
    last_error = sa.Column(sa.String(300), nullable=True)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


def cancel_future_meetings_for_employee(db, org_id, employee_id):
    """Cancel future meetings organized by this employee, detach them from others, and cancel their reminders."""
    now = utcnow_naive()

    # Cancel scheduled reminders belonging to this departing employee.
    db.query(MeetingReminder).filter(
        MeetingReminder.organization_id == org_id,
        MeetingReminder.recipient_employee_id == employee_id,
        MeetingReminder.status == "scheduled",
    ).update({MeetingReminder.status: "cancelled"}, synchronize_session=False)

    # Cancel future meetings organized by this employee.
    org_future_ids = [
        row[0]
        for row in db.query(Meeting.id)
        .filter(
            Meeting.organization_id == org_id,
            Meeting.organizer_employee_id == employee_id,
            Meeting.starts_at > now,
            Meeting.cancelled_at.is_(None),
        )
        .all()
    ]
    if org_future_ids:
        db.query(Meeting).filter(
            Meeting.organization_id == org_id,
            Meeting.id.in_(org_future_ids),
        ).update(
            {
                Meeting.cancelled_at: now,
                Meeting.revision: Meeting.revision + 1,
                Meeting.updated_at: now,
            },
            synchronize_session=False,
        )
        db.query(MeetingReminder).filter(
            MeetingReminder.organization_id == org_id,
            MeetingReminder.meeting_id.in_(org_future_ids),
            MeetingReminder.status == "scheduled",
        ).update({MeetingReminder.status: "cancelled"}, synchronize_session=False)

    # Detach from future non-cancelled meetings where they are a participant.
    future_ids = [
        row[0]
        for row in db.query(Meeting.id)
        .join(
            MeetingParticipant,
            (MeetingParticipant.organization_id == Meeting.organization_id)
            & (MeetingParticipant.meeting_id == Meeting.id),
        )
        .filter(
            Meeting.organization_id == org_id,
            Meeting.starts_at > now,
            Meeting.cancelled_at.is_(None),
            MeetingParticipant.employee_id == employee_id,
        )
        .all()
    ]
    if not future_ids:
        return

    db.query(MeetingParticipant).filter(
        MeetingParticipant.organization_id == org_id,
        MeetingParticipant.employee_id == employee_id,
        MeetingParticipant.meeting_id.in_(future_ids),
    ).delete(synchronize_session=False)

    for meeting in (
        db.query(Meeting)
        .filter(
            Meeting.organization_id == org_id,
            Meeting.id.in_(future_ids),
            Meeting.cancelled_at.is_(None),
        )
        .all()
    ):
        remaining = (
            db.query(MeetingParticipant)
            .filter_by(
                organization_id=org_id,
                meeting_id=meeting.id,
            )
            .count()
        )
        min_required = 2 if meeting.meeting_type in PRIVATE_MEETING_TYPES else 1
        if remaining < min_required:
            meeting.cancelled_at = now
            db.query(MeetingReminder).filter(
                MeetingReminder.organization_id == org_id,
                MeetingReminder.meeting_id == meeting.id,
                MeetingReminder.status == "scheduled",
            ).update({MeetingReminder.status: "cancelled"}, synchronize_session=False)
        meeting.revision += 1
        meeting.updated_at = now
