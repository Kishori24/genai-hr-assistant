"""HR meeting scheduling, AI coordination, reminders, consent-gated transcripts, minutes, action items, and OAuth calendar sync."""

import hmac
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

logger = logging.getLogger(__name__)

from app.models.job_interview import JobInterview
from app.models.leave import LeaveRequest
from app.models.meeting import (
    MEETING_PROVIDERS,
    MEETING_TYPES,
    PRIVATE_MEETING_TYPES,
    Meeting,
    MeetingActionItem,
    MeetingMinutes,
    MeetingParticipant,
    MeetingProviderConnection,
    MeetingReminder,
    MeetingTranscript,
)
from app.models.organization import Employee, Organization, utcnow_naive
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from app.routes.reporting import _people
from app.services.meeting_ai import (
    AIUnavailableError,
    _local_parse_meeting,
    coordinate_meeting_nl,
    summarize_meeting_transcript,
)
from app.services.meeting_providers import (
    build_authorize_url,
    decrypt_token,
    encrypt_token,
    exchange_code,
    hash_state,
    missing_env_for,
    provider_specs,
    sync_create_event,
)
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

router = APIRouter(prefix="/api/v1/organizations/{org_id}/meetings", tags=["Meetings"])

MeetingType = Literal[
    "hr_meeting",
    "one_on_one",
    "induction",
    "team_meeting",
    "performance_review",
    "exit_interview",
]
MeetingProvider = Literal[
    "google_calendar",
    "google_meet",
    "outlook",
    "microsoft_teams",
    "zoom",
]
ActionStatus = Literal["open", "in_progress", "completed"]

MAX_PARTICIPANTS = 50
MIN_DURATION = timedelta(minutes=15)
MAX_DURATION = timedelta(hours=8)


def _strip_control_chars(value: str, *, allow_newlines: bool) -> str:
    for ch in value:
        code = ord(ch)
        if allow_newlines and ch in ("\n", "\r", "\t"):
            continue
        if code < 32 or code == 127:
            raise ValueError("Control characters are not allowed.")
    return value


class AvailabilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    participant_ids: list[UUID] = Field(min_length=1, max_length=MAX_PARTICIPANTS)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    exclude_meeting_id: UUID | None = None


class MeetingBooking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=140)
    meeting_type: MeetingType = "hr_meeting"
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    participant_ids: list[UUID] = Field(min_length=1, max_length=MAX_PARTICIPANTS)
    location_or_link: str | None = Field(default=None, max_length=500)
    agenda: str | None = Field(default=None, max_length=1500)
    reminder_minutes: list[int] = Field(default_factory=lambda: [15], max_length=5)
    sync_provider: MeetingProvider | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = _strip_control_chars(value.strip(), allow_newlines=False)
        if len(cleaned) < 2:
            raise ValueError("Title must be at least 2 characters.")
        return cleaned

    @field_validator("location_or_link")
    @classmethod
    def _clean_location(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _strip_control_chars(value.strip(), allow_newlines=False)
        if not cleaned:
            return None
        if "://" in cleaned:
            parsed = urlparse(cleaned)
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                raise ValueError("Meeting links must use http:// or https://.")
        elif ":" in cleaned.split()[0] and cleaned.split()[0].lower().startswith(
            ("javascript:", "data:", "vbscript:")
        ):
            raise ValueError("Unsupported link scheme.")
        return cleaned

    @field_validator("agenda")
    @classmethod
    def _clean_agenda(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _strip_control_chars(value.strip(), allow_newlines=True)
        return cleaned or None

    @field_validator("reminder_minutes")
    @classmethod
    def _clean_reminders(cls, values: list[int]) -> list[int]:
        deduped = []
        for v in values:
            if not (5 <= int(v) <= 10080):
                raise ValueError(
                    "Reminder offsets must be between 5 and 10080 minutes."
                )
            if int(v) not in deduped:
                deduped.append(int(v))
        return sorted(deduped)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=1)


class MeetingChange(MeetingBooking, Revision):
    pass


class AIPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruction: str = Field(min_length=4, max_length=600)


class ProviderCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=2, max_length=2000)
    state: str = Field(min_length=10, max_length=300)


class TranscriptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_confirmed: Literal[True]
    consent_note: str = Field(min_length=4, max_length=300)
    transcript_text: str = Field(min_length=10, max_length=40000)

    @field_validator("consent_note")
    @classmethod
    def _clean_note(cls, value: str) -> str:
        cleaned = _strip_control_chars(value.strip(), allow_newlines=False)
        if len(cleaned) < 4:
            raise ValueError("Record how participant consent was obtained.")
        return cleaned

    @field_validator("transcript_text")
    @classmethod
    def _clean_transcript(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Transcript text is too short.")
        return cleaned


class MinutesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=5, max_length=8000)
    decisions: str | None = Field(default=None, max_length=4000)


class ActionItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=240)
    assignee_employee_id: UUID | None = None
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = _strip_control_chars(value.strip(), allow_newlines=False)
        if len(cleaned) < 2:
            raise ValueError("Action item title must be at least 2 characters.")
        return cleaned


class ActionItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=1)
    title: str | None = Field(default=None, min_length=2, max_length=240)
    assignee_employee_id: UUID | None = None
    due_date: date | None = None
    status: ActionStatus | None = None


def _staff(ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    return db, member


def _staff_read(ctx=Depends(employee_context)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    return db, member


def _utc_window(starts_at: AwareDatetime, ends_at: AwareDatetime):
    try:
        start = starts_at.astimezone(timezone.utc).replace(tzinfo=None)
        end = ends_at.astimezone(timezone.utc).replace(tzinfo=None)
    except OverflowError as exc:
        raise HTTPException(422, "Invalid date range.") from exc
    if start <= utcnow_naive() or not MIN_DURATION <= (end - start) <= MAX_DURATION:
        raise HTTPException(
            422, "Choose a future meeting between 15 minutes and 8 hours."
        )
    return start, end


def _resolve_participants(db, org_id, participant_ids: list[UUID]):
    ordered_ids = list(dict.fromkeys(participant_ids))
    if not ordered_ids:
        raise HTTPException(422, "Select at least one active participant.")
    rows = _people(db, org_id).filter(Employee.id.in_(ordered_ids)).all()
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(ordered_ids):
        raise HTTPException(404, "Active employee not found.")
    return [by_id[eid] for eid in ordered_ids]


def _can_view(row: Meeting, my_emp_id, participant_ids: set, is_staff: bool) -> bool:
    if row.organizer_employee_id == my_emp_id or my_emp_id in participant_ids:
        return True
    if not is_staff:
        return False
    return row.meeting_type not in PRIVATE_MEETING_TYPES


def _can_manage(row: Meeting, my_emp_id, is_staff: bool) -> bool:
    if not is_staff:
        return False
    if row.meeting_type in PRIVATE_MEETING_TYPES:
        return row.organizer_employee_id == my_emp_id
    return True


def _serialize(
    row: Meeting,
    organizer_name: str,
    participants: list[dict],
    my_emp_id,
    is_staff: bool,
    extras: dict | None = None,
) -> dict:
    extras = extras or {}
    return {
        "id": row.id,
        "title": row.title,
        "meeting_type": row.meeting_type,
        "private": row.meeting_type in PRIVATE_MEETING_TYPES,
        "organizer_employee_id": row.organizer_employee_id,
        "organizer_name": organizer_name,
        "starts_at": row.starts_at.replace(tzinfo=timezone.utc),
        "ends_at": row.ends_at.replace(tzinfo=timezone.utc),
        "location_or_link": row.location_or_link,
        "agenda": row.agenda,
        "external_provider": row.external_provider,
        "external_event_id": row.external_event_id,
        "sync_status": row.sync_status,
        "sync_error": row.sync_error,
        "revision": row.revision,
        "cancelled": row.cancelled_at is not None,
        "can_manage": _can_manage(row, my_emp_id, is_staff)
        and row.cancelled_at is None,
        "participants": participants,
        "has_transcript": extras.get("has_transcript", False),
        "has_minutes": extras.get("has_minutes", False),
        "open_action_items": extras.get("open_action_items", 0),
        "reminder_minutes": extras.get("reminder_minutes", []),
    }


def _load_participants_map(db, org_id, meeting_ids: list) -> dict:
    if not meeting_ids:
        return {}
    rows = (
        db.query(
            MeetingParticipant.meeting_id,
            Employee.id,
            Employee.full_name,
            Employee.job_title,
        )
        .join(
            Employee,
            (MeetingParticipant.employee_id == Employee.id)
            & (MeetingParticipant.organization_id == Employee.organization_id),
        )
        .filter(
            MeetingParticipant.organization_id == org_id,
            MeetingParticipant.meeting_id.in_(meeting_ids),
        )
        .order_by(Employee.full_name, Employee.id)
        .all()
    )
    grouped: dict = {mid: [] for mid in meeting_ids}
    for mid, eid, name, title in rows:
        grouped.setdefault(mid, []).append({"id": eid, "name": name, "title": title})
    return grouped


def _load_extras(db, org_id, meeting_ids: list, my_emp_id) -> dict:
    if not meeting_ids:
        return {}
    transcripts = {
        mid
        for (mid,) in db.query(MeetingTranscript.meeting_id)
        .filter(
            MeetingTranscript.organization_id == org_id,
            MeetingTranscript.meeting_id.in_(meeting_ids),
        )
        .all()
    }
    minutes = {
        mid
        for (mid,) in db.query(MeetingMinutes.meeting_id)
        .filter(
            MeetingMinutes.organization_id == org_id,
            MeetingMinutes.meeting_id.in_(meeting_ids),
        )
        .all()
    }
    open_counts: dict = {}
    for (mid,) in (
        db.query(MeetingActionItem.meeting_id)
        .filter(
            MeetingActionItem.organization_id == org_id,
            MeetingActionItem.meeting_id.in_(meeting_ids),
            MeetingActionItem.status != "completed",
        )
        .all()
    ):
        open_counts[mid] = open_counts.get(mid, 0) + 1
    reminders: dict = {}
    for mid, mins in (
        db.query(MeetingReminder.meeting_id, MeetingReminder.minutes_before)
        .filter(
            MeetingReminder.organization_id == org_id,
            MeetingReminder.meeting_id.in_(meeting_ids),
            MeetingReminder.recipient_employee_id == my_emp_id,
            MeetingReminder.status.in_(("scheduled", "sent")),
        )
        .order_by(MeetingReminder.minutes_before)
        .all()
    ):
        reminders.setdefault(mid, []).append(mins)
    return {
        mid: {
            "has_transcript": mid in transcripts,
            "has_minutes": mid in minutes,
            "open_action_items": open_counts.get(mid, 0),
            "reminder_minutes": reminders.get(mid, []),
        }
        for mid in meeting_ids
    }


def _serialize_one(db, org_id, row: Meeting, my_emp_id, is_staff: bool) -> dict:
    organizer = (
        db.query(Employee.full_name)
        .filter_by(organization_id=org_id, id=row.organizer_employee_id)
        .scalar()
        or "Former employee"
    )
    participants = _load_participants_map(db, org_id, [row.id]).get(row.id, [])
    extras = _load_extras(db, org_id, [row.id], my_emp_id).get(row.id, {})
    return _serialize(row, organizer, participants, my_emp_id, is_staff, extras)


def _sync_reminders(
    db,
    org_id,
    row: Meeting,
    recipient_ids: list,
    reminder_minutes: list[int],
    *,
    clear_all: bool = False,
):
    """Keep reminders aligned with current meeting time and participants."""
    q = db.query(MeetingReminder).filter(
        MeetingReminder.organization_id == org_id,
        MeetingReminder.meeting_id == row.id,
    )
    if not clear_all:
        q = q.filter(MeetingReminder.status == "scheduled")
    q.delete(synchronize_session=False)
    now = utcnow_naive()
    for emp_id in set(recipient_ids):
        for offset in reminder_minutes:
            remind_at = row.starts_at - timedelta(minutes=offset)
            if remind_at < now:
                remind_at = now
            exists = (
                db.query(MeetingReminder.id)
                .filter_by(
                    meeting_id=row.id,
                    recipient_employee_id=emp_id,
                    minutes_before=offset,
                )
                .first()
            )
            if not exists:
                db.add(
                    MeetingReminder(
                        organization_id=org_id,
                        meeting_id=row.id,
                        recipient_employee_id=emp_id,
                        minutes_before=offset,
                        remind_at=remind_at,
                        status="scheduled",
                    )
                )


def _find_conflicts(
    db, org_id, participants: list[Employee], start, end, exclude_meeting_id=None
) -> list[dict]:
    """Return privacy-safe busy statuses without exposing event details."""
    emp_ids = [emp.id for emp in participants]
    user_ids = [emp.user_id for emp in participants if emp.user_id]
    busy_emp_ids: set = set()

    meeting_q = (
        db.query(MeetingParticipant.employee_id)
        .join(
            Meeting,
            (MeetingParticipant.organization_id == Meeting.organization_id)
            & (MeetingParticipant.meeting_id == Meeting.id),
        )
        .filter(
            Meeting.organization_id == org_id,
            Meeting.cancelled_at.is_(None),
            Meeting.starts_at < end,
            Meeting.ends_at > start,
            MeetingParticipant.employee_id.in_(emp_ids),
        )
    )
    if exclude_meeting_id is not None:
        meeting_q = meeting_q.filter(Meeting.id != exclude_meeting_id)
    for (eid,) in meeting_q.all():
        busy_emp_ids.add(eid)

    if user_ids:
        end_date = (end - timedelta(microseconds=1)).date()
        leave_users = {
            uid
            for (uid,) in db.query(LeaveRequest.user_id)
            .filter(
                LeaveRequest.organization_id == org_id,
                LeaveRequest.user_id.in_(user_ids),
                LeaveRequest.status == "approved",
                LeaveRequest.end_date >= start.date(),
                LeaveRequest.start_date <= end_date,
            )
            .all()
        }
        for emp in participants:
            if emp.user_id in leave_users:
                busy_emp_ids.add(emp.id)

        interview_rows = (
            db.query(
                JobInterview.interviewer_user_id,
                JobInterview.starts_at,
                JobInterview.duration_minutes,
            )
            .filter(
                JobInterview.organization_id == org_id,
                JobInterview.status == "scheduled",
                JobInterview.interviewer_user_id.in_(user_ids),
                JobInterview.starts_at < end,
            )
            .all()
        )
        busy_interviewers = {
            i_uid
            for i_uid, i_start, i_duration in interview_rows
            if i_start + timedelta(minutes=i_duration) > start
        }
        for emp in participants:
            if emp.user_id in busy_interviewers:
                busy_emp_ids.add(emp.id)

    return [
        {"id": emp.id, "name": emp.full_name}
        for emp in participants
        if emp.id in busy_emp_ids
    ]


def _existing_visible(
    db, member, my_emp_id, meeting_id: UUID
) -> tuple[Meeting, list[dict]]:
    row = (
        db.query(Meeting)
        .filter_by(organization_id=member.organization_id, id=meeting_id)
        .first()
    )
    if not row:
        raise HTTPException(404, "Meeting not found.")
    parts = _load_participants_map(db, member.organization_id, [row.id]).get(row.id, [])
    if not _can_view(
        row, my_emp_id, {p["id"] for p in parts}, member.role in STAFF_ROLES
    ):
        raise HTTPException(404, "Meeting not found.")
    return row, parts


def _existing_manageable(
    db, member, my_emp_id, meeting_id: UUID, expected_revision: int | None = None
) -> Meeting:
    row = (
        db.query(Meeting)
        .filter_by(organization_id=member.organization_id, id=meeting_id)
        .first()
    )
    if not row or not _can_manage(row, my_emp_id, member.role in STAFF_ROLES):
        raise HTTPException(404, "Meeting not found.")
    if expected_revision is not None:
        if (
            row.cancelled_at is not None
            or row.starts_at <= utcnow_naive()
            or row.revision != expected_revision
        ):
            raise HTTPException(
                409, "Meeting changed or already started. Refresh the schedule."
            )
    return row


def _commit_audit(db, member, row: Meeting, event: str, meta: dict):
    db.flush()
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        f"meeting.{event}",
        "meeting",
        str(row.id),
        meta,
    )


def _serialize_action_item(
    item: MeetingActionItem, assignee_name: str | None, meeting_title: str | None = None
) -> dict:
    payload = {
        "id": item.id,
        "meeting_id": item.meeting_id,
        "title": item.title,
        "assignee_employee_id": item.assignee_employee_id,
        "assignee_name": assignee_name,
        "due_date": item.due_date.isoformat() if item.due_date else None,
        "status": item.status,
        "completed_at": (
            item.completed_at.replace(tzinfo=timezone.utc)
            if item.completed_at
            else None
        ),
        "revision": item.revision,
    }
    if meeting_title is not None:
        payload["meeting_title"] = meeting_title
    return payload


async def _try_external_sync(
    db, member, row: Meeting, participants: list[Employee], provider_id: str | None
):
    if not provider_id:
        return
    row.external_provider = provider_id
    missing = missing_env_for(provider_id)
    if missing:
        row.sync_status = "not_configured"
        row.sync_error = f"Missing server configuration: {', '.join(missing)}"[:500]
        return
    conn = (
        db.query(MeetingProviderConnection)
        .filter_by(
            organization_id=member.organization_id,
            user_id=member.user_id,
            provider=provider_id,
            status="connected",
        )
        .first()
    )
    if not conn or not conn.access_token_encrypted:
        row.sync_status = "not_configured"
        row.sync_error = "Connect your account in Integrations before syncing."
        return
    try:
        token = decrypt_token(conn.access_token_encrypted)
        result = await sync_create_event(
            provider_id,
            token,
            title=row.title,
            starts_at_iso=row.starts_at.replace(tzinfo=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            ends_at_iso=row.ends_at.replace(tzinfo=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            description=row.agenda,
            attendee_emails=[p.email for p in participants if p.email],
        )
        row.external_event_id = result["event_id"]
        if result.get("meeting_url") and not row.location_or_link:
            row.location_or_link = result["meeting_url"][:500]
        row.sync_status = "synced"
        row.sync_error = None
    except Exception:
        logger.exception(
            "External calendar sync failed for meeting %s provider %s",
            row.id,
            provider_id,
        )
        row.sync_status = "failed"
        row.sync_error = "Calendar sync failed. Please retry or reconnect the provider."


async def _save_meeting(
    db, member, my_emp, body: MeetingBooking, existing: Meeting | None = None
) -> dict:
    org = member.organization_id
    start, end = _utc_window(body.starts_at, body.ends_at)
    participants = _resolve_participants(db, org, body.participant_ids)
    busy = _find_conflicts(
        db,
        org,
        participants,
        start,
        end,
        exclude_meeting_id=existing.id if existing else None,
    )
    if busy:
        names = ", ".join(item["name"] for item in busy[:5])
        if len(busy) > 5:
            names += f" and {len(busy) - 5} more"
        raise HTTPException(409, f"Unavailable during this time: {names}.")

    now = utcnow_naive()
    time_changed = False
    if existing:
        # Protect previously recorded confidential transcripts/minutes from silent audience expansion.
        has_records = bool(
            db.query(MeetingTranscript.id)
            .filter_by(organization_id=org, meeting_id=existing.id)
            .first()
            or db.query(MeetingMinutes.id)
            .filter_by(organization_id=org, meeting_id=existing.id)
            .first()
        )
        if has_records:
            old_private = existing.meeting_type in PRIVATE_MEETING_TYPES
            new_private = body.meeting_type in PRIVATE_MEETING_TYPES
            if old_private != new_private:
                raise HTTPException(
                    409,
                    "Cannot change meeting privacy classification after transcripts or minutes are recorded.",
                )
            existing_pids = {
                pid
                for (pid,) in db.query(MeetingParticipant.employee_id).filter_by(
                    organization_id=org, meeting_id=existing.id
                )
            }
            new_pids = {emp.id for emp in participants}
            if not new_pids.issubset(existing_pids):
                raise HTTPException(
                    409,
                    "Cannot add new participants after confidential transcripts or minutes are recorded.",
                )
        time_changed = existing.starts_at != start or existing.ends_at != end
        row = existing
        row.revision += 1
        row.updated_at = now
        event = "rescheduled"
    else:
        row = Meeting(organization_id=org, organizer_employee_id=my_emp.id)
        db.add(row)
        event = "scheduled"

    row.title = body.title
    row.meeting_type = body.meeting_type
    row.starts_at = start
    row.ends_at = end
    row.location_or_link = body.location_or_link
    row.agenda = body.agenda
    if body.sync_provider:
        await _try_external_sync(db, member, row, participants, body.sync_provider)
    db.flush()

    db.query(MeetingParticipant).filter_by(
        organization_id=org, meeting_id=row.id
    ).delete(synchronize_session=False)
    for emp in participants:
        db.add(
            MeetingParticipant(
                organization_id=org, meeting_id=row.id, employee_id=emp.id
            )
        )

    _sync_reminders(
        db,
        org,
        row,
        [emp.id for emp in participants] + [my_emp.id],
        body.reminder_minutes,
        clear_all=time_changed,
    )

    _commit_audit(
        db,
        member,
        row,
        event,
        {
            "meeting_type": row.meeting_type,
            "private": row.meeting_type in PRIVATE_MEETING_TYPES,
            "revision": row.revision,
            "participant_count": len(participants),
            "sync_status": row.sync_status,
        },
    )
    payload = _serialize_one(db, org, row, my_emp.id, True)
    db.commit()
    return payload


# ---------------------------------------------------------------------------
# Static routes (declared before /{meeting_id})
# ---------------------------------------------------------------------------


@router.get("")
def list_meetings(
    mine: bool = False, include_past: bool = False, ctx=Depends(employee_context)
):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    staff = member.role in STAFF_ROLES and not mine

    query = (
        db.query(Meeting, Employee.full_name)
        .join(
            Employee,
            (Meeting.organizer_employee_id == Employee.id)
            & (Meeting.organization_id == Employee.organization_id),
        )
        .filter(Meeting.organization_id == org)
    )
    if not include_past:
        query = query.filter(Meeting.ends_at > utcnow_naive())
    rows = query.order_by(Meeting.starts_at, Meeting.id).all()

    meeting_ids = [row.id for row, _ in rows]
    participant_map = _load_participants_map(db, org, meeting_ids)
    extras_map = _load_extras(db, org, meeting_ids, my_emp.id)
    items = []
    for row, org_name in rows:
        parts = participant_map.get(row.id, [])
        if not _can_view(row, my_emp.id, {p["id"] for p in parts}, staff):
            continue
        items.append(
            _serialize(row, org_name, parts, my_emp.id, staff, extras_map.get(row.id))
        )

    options = (
        _people(db, org).order_by(Employee.full_name, Employee.id).all()
        if staff
        else []
    )
    return {
        "staff": staff,
        "my_employee_id": my_emp.id,
        "meeting_types": list(MEETING_TYPES),
        "people": [
            {"id": p.id, "name": p.full_name, "title": p.job_title} for p in options
        ],
        "items": items,
    }


@router.post("/availability")
def check_availability(body: AvailabilityRequest, ctx=Depends(_staff_read)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    start, end = _utc_window(body.starts_at, body.ends_at)
    participants = _resolve_participants(db, org, body.participant_ids)

    exclude_id = None
    if body.exclude_meeting_id is not None:
        candidate = (
            db.query(Meeting)
            .filter_by(organization_id=org, id=body.exclude_meeting_id)
            .first()
        )
        if candidate and _can_manage(candidate, my_emp.id, True):
            exclude_id = candidate.id

    busy = _find_conflicts(
        db, org, participants, start, end, exclude_meeting_id=exclude_id
    )
    return {"available": len(busy) == 0, "busy": busy}


@router.post("/ai/plan")
async def ai_plan_meeting(body: AIPlanRequest, ctx=Depends(_staff_read)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    people = _people(db, org).order_by(Employee.full_name, Employee.id).all()
    emp_list = [
        {"id": str(p.id), "name": p.full_name, "title": p.job_title} for p in people
    ]

    controls = (db.get(Organization, org).operating_settings or {}).get(
        "automation", {}
    )
    rows = (
        db.query(Meeting)
        .filter(
            Meeting.organization_id == org,
            Meeting.cancelled_at.is_(None),
            Meeting.ends_at > utcnow_naive(),
        )
        .order_by(Meeting.starts_at)
        .limit(50)
        .all()
    )
    pmap = _load_participants_map(db, org, [r.id for r in rows])
    visible = [
        {
            "id": str(r.id),
            "title": r.title,
            "meeting_type": r.meeting_type,
            "starts_at": r.starts_at.replace(tzinfo=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "ends_at": r.ends_at.replace(tzinfo=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
        }
        for r in rows
        if _can_view(r, my_emp.id, {p["id"] for p in pmap.get(r.id, [])}, True)
    ]

    try:
        if controls.get("meeting_planning"):
            text = body.instruction.casefold()
            contacts = [
                p for p in emp_list if p["name"] and p["name"].casefold() in text
            ]
            targets = [
                r for r in visible if r["title"] and r["title"].casefold() in text
            ]
            plan = await coordinate_meeting_nl(
                body.instruction, contacts, utcnow_naive(), targets
            )
        else:
            plan = _local_parse_meeting(body.instruction, emp_list, utcnow_naive())
            plan.update(
                explanation="External planning is off. Review these locally parsed details.",
                missing_config=[],
            )
    except Exception as exc:
        raise HTTPException(
            502,
            "Meeting planning failed. Check provider configuration or enter details manually.",
        ) from exc

    # Run real privacy-safe availability check if window + participants are resolved.
    availability = None
    if plan.get("participant_ids") and plan.get("starts_at") and plan.get("ends_at"):
        try:
            s_dt = datetime.fromisoformat(str(plan["starts_at"]).replace("Z", "+00:00"))
            e_dt = datetime.fromisoformat(str(plan["ends_at"]).replace("Z", "+00:00"))
            if s_dt.tzinfo and e_dt.tzinfo and e_dt > s_dt:
                resolved = _resolve_participants(
                    db, org, [UUID(pid) for pid in plan["participant_ids"]]
                )
                start_n = s_dt.astimezone(timezone.utc).replace(tzinfo=None)
                end_n = e_dt.astimezone(timezone.utc).replace(tzinfo=None)
                busy = _find_conflicts(db, org, resolved, start_n, end_n)
                availability = {"available": len(busy) == 0, "busy": busy}
        except Exception:
            availability = None

    plan["availability"] = availability
    return plan


@router.get("/providers")
def list_providers(ctx=Depends(_staff_read)):
    db, member = ctx
    connections = {
        c.provider: c
        for c in db.query(MeetingProviderConnection)
        .filter_by(
            organization_id=member.organization_id,
            user_id=member.user_id,
        )
        .all()
    }
    items = []
    for pid, spec in provider_specs().items():
        missing = missing_env_for(pid)
        conn = connections.get(pid)
        items.append(
            {
                "id": pid,
                "label": spec.label,
                "notes": spec.notes,
                "scopes": list(spec.scopes),
                "configured": len(missing) == 0,
                "missing_env": missing,
                "status": conn.status if conn else "disconnected",
                "account_email": conn.account_email if conn else None,
                "last_error": conn.last_error if conn else None,
            }
        )
    return {"providers": items}


@router.post("/providers/{provider}/connect")
def connect_provider(provider: MeetingProvider, ctx=Depends(_staff)):
    db, member = ctx
    missing = missing_env_for(provider)
    if missing:
        raise HTTPException(
            503,
            f"{provider_specs()[provider].label} is not configured on this server. "
            f"Set: {', '.join(missing)}.",
        )
    authorize_url, raw_state = build_authorize_url(provider)
    conn = (
        db.query(MeetingProviderConnection)
        .filter_by(
            organization_id=member.organization_id,
            user_id=member.user_id,
            provider=provider,
        )
        .first()
    )
    if not conn:
        conn = MeetingProviderConnection(
            organization_id=member.organization_id,
            user_id=member.user_id,
            provider=provider,
        )
        db.add(conn)
    conn.oauth_state_hash = hash_state(raw_state)
    conn.oauth_state_expires_at = utcnow_naive() + timedelta(minutes=10)
    conn.last_error = None
    db.commit()
    return {"provider": provider, "authorize_url": authorize_url, "state": raw_state}


@router.post("/providers/{provider}/callback")
async def provider_callback(
    provider: MeetingProvider, body: ProviderCallbackRequest, ctx=Depends(_staff)
):
    db, member = ctx
    conn = (
        db.query(MeetingProviderConnection)
        .filter_by(
            organization_id=member.organization_id,
            user_id=member.user_id,
            provider=provider,
        )
        .first()
    )
    if not conn or not conn.oauth_state_hash or not conn.oauth_state_expires_at:
        raise HTTPException(400, "OAuth connection session not found.")
    if conn.oauth_state_expires_at < utcnow_naive():
        raise HTTPException(400, "OAuth state expired. Restart connection.")
    if not hmac.compare_digest(conn.oauth_state_hash, hash_state(body.state)):
        raise HTTPException(400, "Invalid OAuth state.")
    try:
        tokens = await exchange_code(provider, body.code)
        conn.access_token_encrypted = encrypt_token(tokens["access_token"])
        conn.refresh_token_encrypted = (
            encrypt_token(tokens["refresh_token"])
            if tokens.get("refresh_token")
            else None
        )
        conn.token_expires_at = tokens["expires_at"]
        conn.scopes = tokens["scope"]
        conn.account_email = tokens.get("account_email")
        conn.status = "connected"
        conn.last_error = None
    except Exception:
        logger.exception("OAuth callback exchange failed for provider %s", provider)
        conn.status = "error"
        conn.last_error = "Provider authorization failed. Please retry connecting."
        conn.oauth_state_hash = None
        conn.oauth_state_expires_at = None
        db.commit()
        raise HTTPException(502, "Provider connection failed. Please retry connecting.")
    conn.oauth_state_hash = None
    conn.oauth_state_expires_at = None
    db.commit()
    return {
        "provider": provider,
        "status": conn.status,
        "account_email": conn.account_email,
    }


@router.post("/providers/{provider}/disconnect")
def disconnect_provider(provider: MeetingProvider, ctx=Depends(_staff)):
    db, member = ctx
    conn = (
        db.query(MeetingProviderConnection)
        .filter_by(
            organization_id=member.organization_id,
            user_id=member.user_id,
            provider=provider,
        )
        .first()
    )
    if conn:
        db.delete(conn)
        db.commit()
    return {"provider": provider, "status": "disconnected"}


@router.get("/reminders")
def list_reminders(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    now = utcnow_naive()
    rows = (
        db.query(
            MeetingReminder, Meeting.title, Meeting.starts_at, Meeting.meeting_type
        )
        .join(
            Meeting,
            (MeetingReminder.organization_id == Meeting.organization_id)
            & (MeetingReminder.meeting_id == Meeting.id),
        )
        .filter(
            MeetingReminder.organization_id == org,
            MeetingReminder.recipient_employee_id == my_emp.id,
            MeetingReminder.status.in_(("scheduled", "sent")),
            Meeting.cancelled_at.is_(None),
            Meeting.ends_at > now,
        )
        .order_by(MeetingReminder.remind_at, MeetingReminder.id)
        .all()
    )
    return {
        "items": [
            {
                "id": rem.id,
                "meeting_id": rem.meeting_id,
                "title": title,
                "meeting_type": mtype,
                "minutes_before": rem.minutes_before,
                "remind_at": rem.remind_at.replace(tzinfo=timezone.utc),
                "meeting_starts_at": m_start.replace(tzinfo=timezone.utc),
                "due": rem.remind_at <= now,
                "status": rem.status,
            }
            for rem, title, m_start, mtype in rows
        ]
    }


@router.post("/reminders/{reminder_id}/dismiss")
def dismiss_reminder(reminder_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    rem = (
        db.query(MeetingReminder)
        .filter_by(
            organization_id=org,
            id=reminder_id,
            recipient_employee_id=my_emp.id,
        )
        .first()
    )
    if not rem:
        raise HTTPException(404, "Reminder not found.")
    rem.status = "dismissed"
    rem.dismissed_at = utcnow_naive()
    db.commit()
    return {"id": rem.id, "status": rem.status}


@router.get("/action-items")
def list_all_action_items(mine: bool = False, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES and not mine
    rows = (
        db.query(MeetingActionItem, Meeting, Employee.full_name)
        .join(
            Meeting,
            (MeetingActionItem.organization_id == Meeting.organization_id)
            & (MeetingActionItem.meeting_id == Meeting.id),
        )
        .outerjoin(
            Employee,
            (MeetingActionItem.assignee_employee_id == Employee.id)
            & (MeetingActionItem.organization_id == Employee.organization_id),
        )
        .filter(MeetingActionItem.organization_id == org)
        .order_by(
            MeetingActionItem.status,
            MeetingActionItem.due_date,
            MeetingActionItem.created_at.desc(),
        )
        .all()
    )
    pmap = _load_participants_map(db, org, list({m.id for _, m, _ in rows}))
    items = []
    for item, meeting, assignee_name in rows:
        if not _can_view(
            meeting, my_emp.id, {p["id"] for p in pmap.get(meeting.id, [])}, is_staff
        ):
            continue
        if mine and item.assignee_employee_id != my_emp.id:
            continue
        items.append(_serialize_action_item(item, assignee_name, meeting.title))
    return {"items": items}


# ---------------------------------------------------------------------------
# Meeting CRUD & per-meeting collaboration
# ---------------------------------------------------------------------------


@router.post("", status_code=201)
async def create_meeting(body: MeetingBooking, ctx=Depends(_staff)):
    db, member = ctx
    my_emp = active_employee(db, member.organization_id, member.user_id)
    return await _save_meeting(db, member, my_emp, body)


@router.get("/{meeting_id}")
def get_meeting(meeting_id: UUID, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES
    row, parts = _existing_visible(db, member, my_emp.id, meeting_id)
    organizer_name = (
        db.query(Employee.full_name)
        .filter_by(organization_id=org, id=row.organizer_employee_id)
        .scalar()
        or "Former employee"
    )
    extras = _load_extras(db, org, [row.id], my_emp.id).get(row.id, {})
    return _serialize(row, organizer_name, parts, my_emp.id, is_staff, extras)


@router.post("/{meeting_id}/reschedule")
async def reschedule_meeting(
    meeting_id: UUID, body: MeetingChange, ctx=Depends(_staff)
):
    db, member = ctx
    my_emp = active_employee(db, member.organization_id, member.user_id)
    existing = _existing_manageable(
        db, member, my_emp.id, meeting_id, body.expected_revision
    )
    return await _save_meeting(db, member, my_emp, body, existing=existing)


@router.post("/{meeting_id}/cancel")
def cancel_meeting(meeting_id: UUID, body: Revision, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(
        db, member, my_emp.id, meeting_id, body.expected_revision
    )
    now = utcnow_naive()
    row.cancelled_at = now
    row.revision += 1
    row.updated_at = now
    db.query(MeetingReminder).filter(
        MeetingReminder.organization_id == org,
        MeetingReminder.meeting_id == row.id,
        MeetingReminder.status == "scheduled",
    ).update({MeetingReminder.status: "cancelled"}, synchronize_session=False)
    count = (
        db.query(MeetingParticipant)
        .filter_by(organization_id=org, meeting_id=row.id)
        .count()
    )
    _commit_audit(
        db,
        member,
        row,
        "cancelled",
        {
            "meeting_type": row.meeting_type,
            "private": row.meeting_type in PRIVATE_MEETING_TYPES,
            "revision": row.revision,
            "participant_count": count,
        },
    )
    payload = _serialize_one(db, org, row, my_emp.id, True)
    db.commit()
    return payload


@router.get("/{meeting_id}/collab")
def get_meeting_collab(meeting_id: UUID, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row, _ = _existing_visible(db, member, my_emp.id, meeting_id)

    transcript = (
        db.query(MeetingTranscript)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    minutes = (
        db.query(MeetingMinutes)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    actions = (
        db.query(MeetingActionItem, Employee.full_name)
        .outerjoin(
            Employee,
            (MeetingActionItem.assignee_employee_id == Employee.id)
            & (MeetingActionItem.organization_id == Employee.organization_id),
        )
        .filter(
            MeetingActionItem.organization_id == org,
            MeetingActionItem.meeting_id == row.id,
        )
        .order_by(MeetingActionItem.created_at, MeetingActionItem.id)
        .all()
    )
    reminders = (
        db.query(MeetingReminder)
        .filter_by(
            organization_id=org,
            meeting_id=row.id,
            recipient_employee_id=my_emp.id,
        )
        .order_by(MeetingReminder.minutes_before)
        .all()
    )

    return {
        "meeting_id": row.id,
        "can_manage": _can_manage(row, my_emp.id, member.role in STAFF_ROLES),
        "transcript": (
            {
                "consent_confirmed": transcript.consent_confirmed,
                "consent_note": transcript.consent_note,
                "transcript_text": transcript.transcript_text,
                "updated_at": transcript.updated_at.replace(tzinfo=timezone.utc),
            }
            if transcript
            else None
        ),
        "minutes": (
            {
                "summary": minutes.summary,
                "decisions": minutes.decisions,
                "generated_by": minutes.generated_by,
                "source_model": minutes.source_model,
                "updated_at": minutes.updated_at.replace(tzinfo=timezone.utc),
            }
            if minutes
            else None
        ),
        "action_items": [_serialize_action_item(item, name) for item, name in actions],
        "reminders": [
            {
                "id": r.id,
                "minutes_before": r.minutes_before,
                "remind_at": r.remind_at.replace(tzinfo=timezone.utc),
                "status": r.status,
            }
            for r in reminders
        ],
    }


@router.put("/{meeting_id}/transcript")
def save_transcript(meeting_id: UUID, body: TranscriptRequest, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(db, member, my_emp.id, meeting_id)

    rec = (
        db.query(MeetingTranscript)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    now = utcnow_naive()
    if not rec:
        rec = MeetingTranscript(
            organization_id=org,
            meeting_id=row.id,
            recorded_by_employee_id=my_emp.id,
        )
        db.add(rec)
    rec.consent_confirmed = True
    rec.consent_note = body.consent_note
    rec.transcript_text = body.transcript_text
    rec.recorded_by_employee_id = my_emp.id
    rec.updated_at = now
    _commit_audit(
        db,
        member,
        row,
        "transcript_saved",
        {"consent_confirmed": True, "length": len(body.transcript_text)},
    )
    db.commit()
    return {
        "meeting_id": row.id,
        "consent_confirmed": rec.consent_confirmed,
        "consent_note": rec.consent_note,
        "transcript_text": rec.transcript_text,
        "updated_at": rec.updated_at.replace(tzinfo=timezone.utc),
    }


@router.post("/{meeting_id}/minutes/generate")
async def generate_ai_minutes(
    meeting_id: UUID,
    preview_only: bool = False,
    replace_existing: bool = False,
    ctx=Depends(_staff),
):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(db, member, my_emp.id, meeting_id)
    transcript = (
        db.query(MeetingTranscript)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    if not transcript or not transcript.consent_confirmed:
        raise HTTPException(
            409, "Record a consented transcript before generating AI minutes."
        )

    existing_minutes = (
        db.query(MeetingMinutes)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    if (
        existing_minutes
        and existing_minutes.generated_by == "manual"
        and not replace_existing
        and not preview_only
    ):
        raise HTTPException(
            409,
            "Manual meeting minutes already exist. Preview first or explicitly replace existing minutes.",
        )

    controls = (db.get(Organization, org).operating_settings or {}).get(
        "automation", {}
    )
    if not controls.get("transcript_processing"):
        raise HTTPException(
            403,
            "An administrator must authorize external transcript processing in Governance.",
        )
    parts = _load_participants_map(db, org, [row.id]).get(row.id, [])
    emp_list = [
        {"id": str(p["id"]), "name": p["name"], "title": p["title"]} for p in parts
    ]
    try:
        generated = await summarize_meeting_transcript(
            title=row.title,
            meeting_type=row.meeting_type,
            transcript_text=transcript.transcript_text,
            employees=emp_list,
        )
    except AIUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception:
        logger.warning("AI minutes generation failed")
        raise HTTPException(
            502, "AI minutes generation failed. Please try again later."
        )

    if preview_only:
        return {
            "preview_only": True,
            "summary": generated["summary"],
            "decisions": generated["decisions"],
            "generated_by": "ai",
            "source_model": generated["source_model"],
            "proposed_action_items": generated["action_items"],
            "action_items_created": 0,
        }

    now = utcnow_naive()
    minutes = existing_minutes
    if not minutes:
        minutes = MeetingMinutes(
            organization_id=org,
            meeting_id=row.id,
            created_by_employee_id=my_emp.id,
        )
        db.add(minutes)
    minutes.summary = generated["summary"]
    minutes.decisions = generated["decisions"]
    minutes.generated_by = "ai"
    minutes.source_model = generated["source_model"]
    minutes.updated_at = now

    allowed_assignees = {row.organizer_employee_id} | {p["id"] for p in parts}
    existing_titles = {
        t.strip().lower()
        for (t,) in db.query(MeetingActionItem.title).filter_by(
            organization_id=org, meeting_id=row.id
        )
    }
    created_actions = []
    for raw in generated["action_items"]:
        clean_title = (raw.get("title") or "").strip()
        if not clean_title or clean_title.lower() in existing_titles:
            continue
        existing_titles.add(clean_title.lower())
        raw_assignee = (
            UUID(raw["assignee_employee_id"])
            if raw.get("assignee_employee_id")
            else None
        )
        assignee_id = raw_assignee if raw_assignee in allowed_assignees else None
        due = None
        if raw.get("due_date"):
            try:
                due = date.fromisoformat(raw["due_date"])
            except ValueError:
                due = None
        item = MeetingActionItem(
            organization_id=org,
            meeting_id=row.id,
            title=clean_title,
            assignee_employee_id=assignee_id,
            due_date=due,
            status="open",
            created_by_employee_id=my_emp.id,
        )
        db.add(item)
        created_actions.append(item)

    _commit_audit(
        db,
        member,
        row,
        "minutes_generated",
        {
            "generated_by": "ai",
            "source_model": generated["source_model"],
            "action_items": len(created_actions),
        },
    )
    db.commit()
    return {
        "summary": minutes.summary,
        "decisions": minutes.decisions,
        "generated_by": minutes.generated_by,
        "source_model": minutes.source_model,
        "action_items_created": len(created_actions),
    }


@router.put("/{meeting_id}/minutes")
def save_manual_minutes(meeting_id: UUID, body: MinutesRequest, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(db, member, my_emp.id, meeting_id)

    minutes = (
        db.query(MeetingMinutes)
        .filter_by(organization_id=org, meeting_id=row.id)
        .first()
    )
    now = utcnow_naive()
    if not minutes:
        minutes = MeetingMinutes(
            organization_id=org,
            meeting_id=row.id,
            created_by_employee_id=my_emp.id,
        )
        db.add(minutes)
    minutes.summary = body.summary.strip()
    minutes.decisions = (
        body.decisions.strip() if body.decisions and body.decisions.strip() else None
    )
    minutes.generated_by = "manual"
    minutes.source_model = None
    minutes.updated_at = now
    _commit_audit(db, member, row, "minutes_saved", {"generated_by": "manual"})
    db.commit()
    return {
        "summary": minutes.summary,
        "decisions": minutes.decisions,
        "generated_by": minutes.generated_by,
        "source_model": None,
        "updated_at": minutes.updated_at.replace(tzinfo=timezone.utc),
    }


@router.post("/{meeting_id}/action-items", status_code=201)
def create_action_item(meeting_id: UUID, body: ActionItemCreate, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(db, member, my_emp.id, meeting_id)

    assignee_name = None
    if body.assignee_employee_id is not None:
        assignee = (
            _people(db, org).filter(Employee.id == body.assignee_employee_id).first()
        )
        if not assignee:
            raise HTTPException(404, "Active employee not found.")
        participant_ids = {
            pid
            for (pid,) in db.query(MeetingParticipant.employee_id).filter_by(
                organization_id=org, meeting_id=row.id
            )
        }
        if (
            body.assignee_employee_id != row.organizer_employee_id
            and body.assignee_employee_id not in participant_ids
        ):
            raise HTTPException(
                422,
                "Action item assignee must be the meeting organizer or a participant.",
            )
        assignee_name = assignee.full_name

    item = MeetingActionItem(
        organization_id=org,
        meeting_id=row.id,
        title=body.title,
        assignee_employee_id=body.assignee_employee_id,
        due_date=body.due_date,
        status="open",
        created_by_employee_id=my_emp.id,
    )
    db.add(item)
    _commit_audit(
        db,
        member,
        row,
        "action_item_created",
        {"has_assignee": body.assignee_employee_id is not None},
    )
    db.commit()
    db.refresh(item)
    return _serialize_action_item(item, assignee_name)


@router.patch("/{meeting_id}/action-items/{item_id}")
def update_action_item(
    meeting_id: UUID, item_id: UUID, body: ActionItemUpdate, ctx=Depends(employee_write)
):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row, _ = _existing_visible(db, member, my_emp.id, meeting_id)

    item = (
        db.query(MeetingActionItem)
        .filter_by(organization_id=org, meeting_id=row.id, id=item_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Action item not found.")

    is_manager = _can_manage(row, my_emp.id, member.role in STAFF_ROLES)
    is_assignee = item.assignee_employee_id == my_emp.id
    if not is_manager and not is_assignee:
        raise HTTPException(
            403, "Only the meeting organizer or assignee can update this action item."
        )
    if not is_manager and any(
        field in body.model_fields_set
        for field in ("title", "assignee_employee_id", "due_date")
    ):
        raise HTTPException(403, "Assignees can only update task status.")
    if item.revision != body.expected_revision:
        raise HTTPException(409, "Action item changed. Refresh before retrying.")

    if "title" in body.model_fields_set and body.title is not None:
        item.title = body.title.strip()
    if "assignee_employee_id" in body.model_fields_set:
        if body.assignee_employee_id is not None:
            assignee = (
                _people(db, org)
                .filter(Employee.id == body.assignee_employee_id)
                .first()
            )
            if not assignee:
                raise HTTPException(404, "Active employee not found.")
        item.assignee_employee_id = body.assignee_employee_id
    if "due_date" in body.model_fields_set:
        item.due_date = body.due_date
    if body.status is not None:
        item.status = body.status
        item.completed_at = utcnow_naive() if body.status == "completed" else None

    item.revision += 1
    item.updated_at = utcnow_naive()
    _commit_audit(
        db,
        member,
        row,
        "action_item_updated",
        {"status": item.status, "revision": item.revision},
    )
    db.commit()

    assignee_name = (
        db.query(Employee.full_name)
        .filter_by(organization_id=org, id=item.assignee_employee_id)
        .scalar()
        if item.assignee_employee_id
        else None
    )
    return _serialize_action_item(item, assignee_name)


@router.delete("/{meeting_id}/action-items/{item_id}", status_code=204)
def delete_action_item(meeting_id: UUID, item_id: UUID, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = _existing_manageable(db, member, my_emp.id, meeting_id)
    item = (
        db.query(MeetingActionItem)
        .filter_by(organization_id=org, meeting_id=row.id, id=item_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Action item not found.")
    db.delete(item)
    _commit_audit(db, member, row, "action_item_deleted", {})
    db.commit()
