"""Explicit attendance events and review of individual timesheet entries."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from app.models.attendance import TimeEntry
from app.models.organization import Employee, utcnow_naive
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/attendance", tags=["Attendance"]
)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(strict=True, ge=1)


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    start: AwareDatetime
    end: AwareDatetime
    reason: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")


class Submit(Revision):
    correction: Correction | None = None


class Review(Revision):
    decision: Literal["approve", "return"]
    note: str = Field(default="", max_length=500, pattern=r"^[^\x00]*$")


def _utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt else None


def _entry(row):
    start, end = row.proposed_start or row.started_at, row.proposed_end or row.ended_at
    return dict(
        id=row.id,
        status=row.status,
        revision=row.revision,
        start=_utc(start),
        end=_utc(end),
        recorded_start=_utc(row.started_at),
        recorded_end=_utc(row.ended_at),
        seconds=int((end - start).total_seconds()) if end else None,
        correction=row.correction,
        review_note=row.review_note,
    )


def _save(db, member, row, event):
    try:
        db.flush()
        _record_audit(
            db,
            member.organization_id,
            member.user_id,
            "attendance." + event,
            "time_entry",
            str(row.id),
            {"revision": row.revision},
        )
        result = _entry(row)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Time entry changed. Refresh attendance.") from exc
    return result


def _find(db, member, entry_id, revision, statuses, own=True):
    query = db.query(TimeEntry).filter_by(
        organization_id=member.organization_id, id=entry_id
    )
    if own:
        query = query.filter_by(user_id=member.user_id)
    row = query.first()
    if not row:
        raise HTTPException(404, "Time entry not found.")
    if row.revision != revision or row.status not in statuses:
        raise HTTPException(409, "Time entry changed. Refresh and review it again.")
    row.revision += 1
    return row


@router.get("")
def overview(offset: int = Query(0, ge=0), ctx=Depends(employee_context)):
    db, m = ctx
    org_entries = db.query(TimeEntry).filter_by(organization_id=m.organization_id)
    mine = org_entries.filter_by(user_id=m.user_id)
    current = mine.filter_by(status="open").first()
    history = (
        mine.filter(TimeEntry.status.notin_(["open", "void"]))
        .order_by(TimeEntry.started_at.desc(), TimeEntry.id.desc())
        .offset(offset)
        .limit(21)
        .all()
    )
    queue = []
    if m.role in STAFF_ROLES:
        pending = org_entries.filter(
            TimeEntry.status == "pending", TimeEntry.user_id != m.user_id
        )
        for row, name in (
            pending.join(
                Employee,
                (Employee.user_id == TimeEntry.user_id)
                & (Employee.organization_id == TimeEntry.organization_id),
            )
            .with_entities(TimeEntry, Employee.full_name)
            .order_by(TimeEntry.updated_at)
            .all()
        ):
            queue.append({**_entry(row), "name": name})
    now = utcnow_naive()
    first = datetime(now.year, now.month, 1)
    total = sum(
        int((end - start).total_seconds())
        for start, end in mine.filter(
            TimeEntry.status == "approved",
            func.coalesce(TimeEntry.proposed_start, TimeEntry.started_at) >= first,
        ).with_entities(
            func.coalesce(TimeEntry.proposed_start, TimeEntry.started_at),
            func.coalesce(TimeEntry.proposed_end, TimeEntry.ended_at),
        )
    )
    week_start = datetime(now.year, now.month, now.day) - timedelta(days=now.weekday())
    week_total = sum(
        int((end - start).total_seconds())
        for start, end in mine.filter(
            TimeEntry.status == "approved",
            func.coalesce(TimeEntry.proposed_start, TimeEntry.started_at) >= week_start,
        ).with_entities(
            func.coalesce(TimeEntry.proposed_start, TimeEntry.started_at),
            func.coalesce(TimeEntry.proposed_end, TimeEntry.ended_at),
        )
    )
    regular_cap = 40 * 3600
    return {
        "open": _entry(current) if current else None,
        "history": [_entry(r) for r in history[:20]],
        "more": len(history) > 20,
        "can_review": m.role in STAFF_ROLES,
        "queue": queue,
        "approved_month_seconds": total,
        "approved_week_seconds": week_total,
        "regular_week_seconds": min(week_total, regular_cap),
        "overtime_week_seconds": max(0, week_total - regular_cap),
    }


@router.post("/clock-in", status_code=201)
def clock_in(ctx=Depends(employee_write)):
    db, m = ctx
    if (
        db.query(TimeEntry)
        .filter_by(organization_id=m.organization_id, user_id=m.user_id, status="open")
        .first()
    ):
        raise HTTPException(409, "Already clocked in. Refresh attendance.")
    row = TimeEntry(
        organization_id=m.organization_id,
        user_id=m.user_id,
        started_at=utcnow_naive(),
        status="open",
    )
    db.add(row)
    return _save(db, m, row, "clock_in")


@router.post("/{entry_id}/clock-out")
def clock_out(entry_id: UUID, body: Revision, ctx=Depends(employee_write)):
    db, m = ctx
    row = _find(db, m, entry_id, body.expected_revision, {"open"})
    row.ended_at = utcnow_naive()
    row.status = "draft"
    return _save(db, m, row, "clock_out")


def _validate(db, row):
    start, end = row.proposed_start or row.started_at, row.proposed_end or row.ended_at
    if end > utcnow_naive() or end <= start or end - start > timedelta(hours=24):
        raise HTTPException(422, "Enter a past interval of up to 24 hours.")
    if (
        db.query(TimeEntry.id)
        .filter(
            TimeEntry.organization_id == row.organization_id,
            TimeEntry.user_id == row.user_id,
            TimeEntry.id != row.id,
            TimeEntry.status.in_(["pending", "approved", "open"]),
            func.coalesce(TimeEntry.proposed_start, TimeEntry.started_at) < end,
            (TimeEntry.status == "open")
            | (func.coalesce(TimeEntry.proposed_end, TimeEntry.ended_at) > start),
        )
        .first()
    ):
        raise HTTPException(409, "Time overlaps an open, submitted or approved entry.")


@router.post("/{entry_id}/submit")
def submit(entry_id: UUID, body: Submit, ctx=Depends(employee_write)):
    db, m = ctx
    row = _find(db, m, entry_id, body.expected_revision, {"draft", "returned"})
    correction = body.correction
    row.proposed_start = row.proposed_end = row.correction = row.review_note = None
    if correction:
        try:
            row.proposed_start = correction.start.astimezone(timezone.utc).replace(
                tzinfo=None
            )
            row.proposed_end = correction.end.astimezone(timezone.utc).replace(
                tzinfo=None
            )
        except OverflowError as exc:
            raise HTTPException(422, "Invalid correction dates.") from exc
        if abs(row.proposed_start - row.started_at) > timedelta(days=1):
            raise HTTPException(422, "Correct the start within one day of clock-in.")
        row.correction = correction.reason
    _validate(db, row)
    row.status = "pending"
    return _save(db, m, row, "correction_requested" if correction else "submitted")


@router.post("/{entry_id}/review")
def review(entry_id: UUID, body: Review, ctx=Depends(employee_write)):
    db, m = ctx
    if m.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    row = _find(db, m, entry_id, body.expected_revision, {"pending"}, own=False)
    if row.user_id == m.user_id:
        raise HTTPException(403, "You cannot review your own time.")
    if body.decision == "approve":
        active_employee(db, m.organization_id, row.user_id)
        _validate(db, row)
        row.status = "approved"
    else:
        if not body.note:
            raise HTTPException(422, "Explain what needs correction.")
        row.status = "returned"
    row.review_note = body.note or None
    return _save(db, m, row, row.status)
