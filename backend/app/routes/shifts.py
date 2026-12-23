"""UTC shift intervals are half-open, so adjacent shifts are allowed."""

from datetime import timedelta, timezone
from uuid import UUID

from app.models.leave import LeaveRequest
from app.models.organization import Employee, utcnow_naive
from app.models.shift import Shift
from app.routes.employee_context import employee_context, employee_write
from app.routes.organizations import STAFF_ROLES, _record_audit
from app.routes.reporting import _people
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/organizations/{org_id}/shifts", tags=["Attendance"])


class Booking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=1)


class Change(Booking, Revision):
    pass


def _staff(ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    return db, member


def _item(row, name):
    return dict(
        id=row.id,
        employee_id=row.employee_id,
        name=name,
        revision=row.revision,
        starts_at=row.starts_at.replace(tzinfo=timezone.utc),
        ends_at=row.ends_at.replace(tzinfo=timezone.utc),
        cancelled=row.cancelled_at is not None,
    )


@router.get("")
def schedule(mine: bool = False, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    staff = member.role in STAFF_ROLES and not mine
    rows = (
        db.query(Shift, Employee.full_name)
        .join(
            Employee,
            (
                (Shift.employee_id == Employee.id)
                & (Shift.organization_id == Employee.organization_id)
            ),
        )
        .filter(Shift.organization_id == org, Shift.ends_at > utcnow_naive())
    )
    if not staff:
        rows = rows.filter(Employee.user_id == member.user_id)
    options = (
        _people(db, org).order_by(Employee.full_name, Employee.id).all()
        if staff
        else []
    )
    return {
        "staff": staff,
        "people": [
            {"id": p.id, "name": p.full_name, "title": p.job_title} for p in options
        ],
        "items": [
            _item(row, name) for row, name in rows.order_by(Shift.starts_at, Shift.id)
        ],
    }


def _existing(db, member, shift_id, revision):
    row = (
        db.query(Shift)
        .filter_by(organization_id=member.organization_id, id=shift_id)
        .first()
    )
    if not row:
        raise HTTPException(404, "Shift not found.")
    if row.cancelled_at or row.starts_at <= utcnow_naive() or row.revision != revision:
        raise HTTPException(
            409, "Shift changed or already started. Refresh the schedule."
        )
    return row


def _save(db, member, row, event):
    db.flush()
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "shift." + event,
        "shift",
        str(row.id),
        {"revision": row.revision, "employee_id": str(row.employee_id)},
    )
    result = {"id": row.id, "revision": row.revision}
    db.commit()
    return result


def _book(db, member, body, row=None):
    org = member.organization_id
    emp = _people(db, org).filter(Employee.id == body.employee_id).first()
    if not emp:
        raise HTTPException(404, "Active employee not found.")
    try:
        start = body.starts_at.astimezone(timezone.utc).replace(tzinfo=None)
        end = body.ends_at.astimezone(timezone.utc).replace(tzinfo=None)
    except OverflowError as exc:
        raise HTTPException(422, "Invalid date range.") from exc
    if start <= utcnow_naive() or not timedelta(0) < end - start <= timedelta(hours=24):
        raise HTTPException(422, "Choose a future shift of up to 24 hours.")
    if row and row.employee_id != emp.id:
        raise HTTPException(409, "Cancel the original shift before changing employees.")
    conflicts = db.query(Shift.id).filter(
        Shift.organization_id == org,
        Shift.employee_id == emp.id,
        Shift.cancelled_at.is_(None),
        Shift.starts_at < end,
        Shift.ends_at > start,
    )
    if row:
        conflicts = conflicts.filter(Shift.id != row.id)
    if conflicts.first():
        raise HTTPException(409, "This employee has an overlapping shift.")
    if (
        db.query(LeaveRequest.id)
        .filter(
            LeaveRequest.organization_id == org,
            LeaveRequest.user_id == emp.user_id,
            LeaveRequest.status == "approved",
            LeaveRequest.end_date >= start.date(),
            LeaveRequest.start_date <= (end - timedelta(microseconds=1)).date(),
        )
        .first()
    ):
        raise HTTPException(409, "This shift overlaps approved leave.")
    if row:
        row.revision += 1
        event = "rescheduled"
    else:
        row = Shift(organization_id=org, employee_id=emp.id)
        db.add(row)
        event = "scheduled"
    row.starts_at, row.ends_at = start, end
    return _save(db, member, row, event)


@router.post("", status_code=201)
def create(body: Booking, ctx=Depends(_staff)):
    return _book(*ctx, body)


@router.post("/{shift_id}/reschedule")
def reschedule(shift_id: UUID, body: Change, ctx=Depends(_staff)):
    return _book(*ctx, body, _existing(*ctx, shift_id, body.expected_revision))


@router.post("/{shift_id}/cancel")
def cancel(shift_id: UUID, body: Revision, ctx=Depends(_staff)):
    row = _existing(*ctx, shift_id, body.expected_revision)
    row.cancelled_at = utcnow_naive()
    row.revision += 1
    return _save(*ctx, row, "cancelled")


# ---------------------------------------------------------------------------
# Recurring shift roster templates
# ---------------------------------------------------------------------------

from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.shift import ShiftTemplate


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    title: str = Field(min_length=2, max_length=120)
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_minute: int = Field(ge=0, le=1439)
    duration_minutes: int = Field(ge=15, le=720)
    timezone_name: str = Field(default="UTC", min_length=1, max_length=64)


class GenerateRoster(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    end_date: date


def _serialize_tpl(tpl: ShiftTemplate, emp_name: str) -> dict:
    return {
        "id": tpl.id,
        "employee_id": tpl.employee_id,
        "employee_name": emp_name,
        "title": tpl.title,
        "weekdays": [int(x) for x in tpl.weekdays.split(",") if x.strip() != ""],
        "start_minute": tpl.start_minute,
        "duration_minutes": tpl.duration_minutes,
        "timezone_name": tpl.timezone_name,
    }


@router.get("/templates")
def list_templates(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    is_staff = member.role in STAFF_ROLES
    query = (
        db.query(ShiftTemplate, Employee.full_name)
        .join(
            Employee,
            (ShiftTemplate.employee_id == Employee.id)
            & (ShiftTemplate.organization_id == Employee.organization_id),
        )
        .filter(ShiftTemplate.organization_id == org)
    )
    if not is_staff:
        query = query.filter(Employee.user_id == member.user_id)
    rows = query.order_by(ShiftTemplate.created_at.desc()).all()
    return {"items": [_serialize_tpl(tpl, name) for tpl, name in rows]}


@router.post("/templates", status_code=201)
def create_template(body: TemplateCreate, ctx=Depends(_staff)):
    db, member = ctx
    org = member.organization_id
    emp = _people(db, org).filter(Employee.id == body.employee_id).first()
    if not emp:
        raise HTTPException(404, "Active employee not found.")
    days = sorted({int(d) for d in body.weekdays})
    if any(d < 0 or d > 6 for d in days):
        raise HTTPException(422, "Weekdays must be between 0 (Mon) and 6 (Sun).")
    try:
        ZoneInfo(body.timezone_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise HTTPException(422, "Invalid IANA timezone name.") from exc

    tpl = ShiftTemplate(
        organization_id=org,
        employee_id=emp.id,
        title=body.title.strip(),
        weekdays=",".join(str(d) for d in days),
        start_minute=body.start_minute,
        duration_minutes=body.duration_minutes,
        timezone_name=body.timezone_name,
    )
    db.add(tpl)
    db.flush()
    _record_audit(
        db,
        org,
        member.user_id,
        "shift_template.created",
        "shift_template",
        str(tpl.id),
        {
            "employee_id": str(emp.id),
            "days": days,
            "duration_minutes": body.duration_minutes,
        },
    )
    db.commit()
    db.refresh(tpl)
    return _serialize_tpl(tpl, emp.full_name)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: UUID, ctx=Depends(_staff)):
    db, member = ctx
    tpl = (
        db.query(ShiftTemplate)
        .filter_by(organization_id=member.organization_id, id=template_id)
        .first()
    )
    if not tpl:
        raise HTTPException(404, "Shift template not found.")
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "shift_template.deleted",
        "shift_template",
        str(tpl.id),
        {},
    )
    db.delete(tpl)
    db.commit()


@router.post("/templates/{template_id}/generate")
def generate_from_template(
    template_id: UUID, body: GenerateRoster, ctx=Depends(_staff)
):
    db, member = ctx
    org = member.organization_id
    tpl = db.query(ShiftTemplate).filter_by(organization_id=org, id=template_id).first()
    if not tpl:
        raise HTTPException(404, "Shift template not found.")
    if body.end_date < body.start_date or (body.end_date - body.start_date).days >= 62:
        raise HTTPException(
            422, "Choose a date range up to 62 inclusive calendar days."
        )
    emp = _people(db, org).filter(Employee.id == tpl.employee_id).first()
    if not emp:
        raise HTTPException(404, "Active employee not found.")

    tz = ZoneInfo(tpl.timezone_name)
    weekdays = {int(x) for x in tpl.weekdays.split(",") if x.strip() != ""}
    now = utcnow_naive()
    created = 0
    skipped = 0
    cur = body.start_date
    while cur <= body.end_date:
        if cur.weekday() in weekdays:
            naive_local = datetime.combine(
                cur, time(tpl.start_minute // 60, tpl.start_minute % 60)
            )
            local_start = naive_local.replace(tzinfo=tz, fold=0)
            roundtrip = (
                local_start.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)
            )
            # Skip nonexistent wall-clock times during DST spring-forward transitions.
            if roundtrip != naive_local:
                skipped += 1
                cur += timedelta(days=1)
                continue
            start_utc = local_start.astimezone(timezone.utc).replace(tzinfo=None)
            end_utc = start_utc + timedelta(minutes=tpl.duration_minutes)
            local_end_date = (
                (end_utc - timedelta(microseconds=1))
                .replace(tzinfo=timezone.utc)
                .astimezone(tz)
                .date()
            )
            if start_utc <= now:
                skipped += 1
            else:
                has_shift = (
                    db.query(Shift.id)
                    .filter(
                        Shift.organization_id == org,
                        Shift.employee_id == emp.id,
                        Shift.cancelled_at.is_(None),
                        Shift.starts_at < end_utc,
                        Shift.ends_at > start_utc,
                    )
                    .first()
                )
                has_leave = (
                    emp.user_id
                    and db.query(LeaveRequest.id)
                    .filter(
                        LeaveRequest.organization_id == org,
                        LeaveRequest.user_id == emp.user_id,
                        LeaveRequest.status == "approved",
                        LeaveRequest.end_date >= cur,
                        LeaveRequest.start_date <= local_end_date,
                    )
                    .first()
                )
                if has_shift or has_leave:
                    skipped += 1
                else:
                    db.add(
                        Shift(
                            organization_id=org,
                            employee_id=emp.id,
                            starts_at=start_utc,
                            ends_at=end_utc,
                        )
                    )
                    created += 1
        cur += timedelta(days=1)

    _record_audit(
        db,
        org,
        member.user_id,
        "shift_template.generated",
        "shift_template",
        str(tpl.id),
        {
            "created": created,
            "skipped": skipped,
            "start_date": str(body.start_date),
            "end_date": str(body.end_date),
        },
    )
    db.commit()
    return {"created": created, "skipped": skipped}
