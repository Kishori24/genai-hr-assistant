from datetime import date, timezone
from typing import Literal
from uuid import UUID

from app.models.assignment import Assignment
from app.models.organization import Employee, utcnow_naive
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from app.routes.reporting import _people
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/assignments", tags=["Employee work"]
)


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["performance", "learning", "compliance", "offboarding", "engagement"]
    employee_id: UUID
    title: str = Field(min_length=2, max_length=160, pattern=r"^[^\x00\r\n]+$")
    instructions: str = Field(min_length=5, max_length=2000, pattern=r"^[^\x00]+$")
    due: date


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(strict=True, ge=1)
    action: Literal["submit", "return", "complete", "cancel"]
    note: str = Field(min_length=2, max_length=2000, pattern=r"^[^\x00]+$")


def _event(action, note):
    return {
        "action": action,
        "note": note,
        "at": utcnow_naive().replace(tzinfo=timezone.utc).isoformat(),
    }


def _actions(row, member):
    if row.status in {"completed", "cancelled"}:
        return []
    if row.recipient_id == member.user_id:
        return ["submit"] if row.status in {"assigned", "returned"} else []
    if member.role not in STAFF_ROLES:
        return []
    return ["complete", "return", "cancel"] if row.status == "submitted" else ["cancel"]


def _save(db, member, row, action):
    db.add(row)
    db.flush()
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "assignment." + action,
        "employee_assignment",
        str(row.id),
        {"revision": row.revision, "kind": row.kind},
    )
    result = {"id": row.id, "revision": row.revision, "status": row.status}
    db.commit()
    return result


@router.get("")
def listing(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    me = active_employee(db, org, member.user_id)
    staff = member.role in STAFF_ROLES
    query = (
        db.query(Assignment, Employee.full_name)
        .join(
            Employee,
            (
                (Assignment.organization_id == Employee.organization_id)
                & (Assignment.employee_id == Employee.id)
            ),
        )
        .filter(Assignment.organization_id == org)
    )
    if not staff:
        query = query.filter(
            Assignment.recipient_id == member.user_id, Assignment.employee_id == me.id
        )
    return {
        "staff": staff,
        "today": utcnow_naive().date(),
        "people": (
            [
                {"id": p.id, "name": p.full_name, "email": p.email}
                for p in _people(db, org).order_by(Employee.full_name)
                if p.id != me.id
            ]
            if staff
            else []
        ),
        "items": [
            {
                "id": row.id,
                "kind": row.kind,
                "title": row.title,
                "employee": name,
                "due": row.due,
                "status": row.status,
                "instructions": row.instructions,
                "history": row.history,
                "revision": row.revision,
                "actions": _actions(row, member),
            }
            for row, name in query.order_by(Assignment.due, Assignment.id)
        ],
    }


@router.post("", status_code=201)
def create(body: Create, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    org = member.organization_id
    person = _people(db, org).filter(Employee.id == body.employee_id).first()
    if not person:
        raise HTTPException(404, "Active employee unavailable.")
    if person.user_id == member.user_id or body.due < utcnow_naive().date():
        raise HTTPException(
            422, "Choose another employee and a current or future due date."
        )
    if (
        db.query(Assignment)
        .filter_by(organization_id=org, **body.model_dump(exclude={"instructions"}))
        .filter(Assignment.status.notin_(["completed", "cancelled"]))
        .first()
    ):
        raise HTTPException(
            409, "An open assignment already has this title and due date."
        )
    row = Assignment(
        organization_id=org,
        recipient_id=person.user_id,
        **body.model_dump(),
        history=[_event("assigned", "")]
    )
    return _save(db, member, row, "assigned")


@router.post("/{item_id}")
def transition(item_id: UUID, body: Update, ctx=Depends(employee_write)):
    db, member = ctx
    row = (
        db.query(Assignment)
        .filter_by(organization_id=member.organization_id, id=item_id)
        .first()
    )
    mine = row and row.recipient_id == member.user_id
    if not row or (not mine and member.role not in STAFF_ROLES):
        raise HTTPException(404, "Assignment unavailable.")
    if row.revision != body.revision:
        raise HTTPException(409, "Assignment changed. Refresh before continuing.")
    if body.action not in _actions(row, member):
        raise HTTPException(403, "This decision is unavailable.")
    if (
        body.action != "cancel"
        and not _people(db, member.organization_id)
        .filter(Employee.id == row.employee_id, Employee.user_id == row.recipient_id)
        .first()
    ):
        raise HTTPException(409, "Employee assignment changed. Refer to HR.")
    row.status = {
        "submit": "submitted",
        "complete": "completed",
        "return": "returned",
        "cancel": "cancelled",
    }[body.action]
    row.history = [*row.history, _event(body.action, body.note)]
    row.revision += 1
    return _save(db, member, row, body.action)
