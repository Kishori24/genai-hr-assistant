"""Reviewed compensation statements. No transfer or tax filing endpoints."""

from datetime import timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from app.models.organization import (
    Employee,
    Organization,
    OrganizationMembership,
    utcnow_naive,
)
from app.models.payroll import PayStatement
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import ADMIN_ROLES, STAFF_ROLES, _record_audit
from app.routes.reporting import _people
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/organizations/{org_id}/payroll", tags=["Payroll"])
Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,10})(\.[0-9]{1,2})?$")]


class Statement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    period: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    base: Amount
    additions: Amount
    deductions: Amount
    revision: int = Field(strict=True, ge=0)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(strict=True, ge=1)
    action: Literal["publish", "return", "dispute"]
    reason: str = Field(min_length=3, max_length=600, pattern=r"^[^\x00]+$")


def _currency(db, org):
    return (db.get(Organization, org).operating_settings or {}).get("currency")


def _record(db, member, row, status, **fields):
    row.revision += 1
    row.status = status
    row.history = [
        *row.history,
        dict(
            status=status,
            revision=row.revision,
            at=utcnow_naive().replace(tzinfo=timezone.utc).isoformat(),
            **fields,
        ),
    ]
    db.add(row)
    db.flush()
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "payroll." + status,
        "pay_statement",
        str(row.id),
        {"revision": row.revision},
    )
    result = {"id": row.id, "revision": row.revision, "status": status}
    db.commit()
    return result


def _actions(row, member):
    if row.recipient_id == member.user_id:
        return ["dispute"] if row.status == "published" else []
    if (
        member.role in ADMIN_ROLES
        and row.author_id != member.user_id
        and row.status == "review"
    ):
        return ["publish", "return"]
    if member.role in STAFF_ROLES and row.status in {"returned", "disputed"}:
        return ["revise"]
    return []


@router.get("")
def overview(ctx=Depends(employee_context)):
    db, m = ctx
    org = m.organization_id
    staff = m.role in STAFF_ROLES
    me = active_employee(db, org, m.user_id)
    records = (
        db.query(PayStatement, Employee.full_name)
        .join(
            Employee,
            (
                (Employee.organization_id == PayStatement.organization_id)
                & (Employee.id == PayStatement.employee_id)
            ),
        )
        .filter(PayStatement.organization_id == org)
    )
    if not staff:
        records = records.filter(
            PayStatement.employee_id == me.id, PayStatement.recipient_id == m.user_id
        )
    items = []
    for row, name in records.order_by(PayStatement.period.desc(), Employee.full_name):
        mine = row.recipient_id == m.user_id
        if mine and row.employee_id != me.id:
            continue
        history = row.history
        if mine:
            history = [
                event
                for event in history
                if event["status"] in {"published", "disputed"}
            ]
            if not history:
                continue
        current = next(event for event in reversed(history) if "net" in event)
        items.append(
            dict(
                id=row.id,
                employee_id=row.employee_id,
                name=name,
                period=row.period,
                currency=row.currency,
                revision=history[-1]["revision"],
                status=history[-1]["status"],
                values=current,
                history=history,
                actions=_actions(row, m),
            )
        )
    return {
        "staff": staff,
        "currency": _currency(db, org),
        "items": items,
        "people": (
            [
                {"id": p.id, "name": p.full_name, "email": p.email}
                for p in _people(db, org)
                if p.id != me.id
            ]
            if staff
            else []
        ),
    }


@router.post("")
def prepare(body: Statement, ctx=Depends(employee_write)):
    db, m = ctx
    org = m.organization_id
    if m.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    person = _people(db, org).filter(Employee.id == body.employee_id).first()
    if not person or person.user_id == m.user_id:
        raise HTTPException(409, "Select another active employee.")
    row = (
        db.query(PayStatement)
        .filter_by(organization_id=org, employee_id=person.id, period=body.period)
        .first()
    )
    if row:
        if (
            row.recipient_id != person.user_id
            or row.revision != body.revision
            or "revise" not in _actions(row, m)
        ):
            raise HTTPException(
                409, "This period already exists or has changed. Refresh payroll."
            )
    elif body.revision:
        raise HTTPException(409, "Missing statement. Refresh payroll.")
    else:
        row = PayStatement(
            organization_id=org,
            employee_id=person.id,
            recipient_id=person.user_id,
            period=body.period,
            currency=_currency(db, org),
            revision=0,
            history=[],
        )
    if body.currency != row.currency:
        raise HTTPException(
            409, "Currency changed or missing. Review organization settings."
        )
    gross = Decimal(body.base) + Decimal(body.additions)
    net = gross - Decimal(body.deductions)
    if gross <= 0 or net < 0:
        raise HTTPException(
            422, "Gross must be positive and deductions cannot exceed gross."
        )
    row.author_id = m.user_id
    return _record(
        db,
        m,
        row,
        "review",
        base=body.base,
        additions=body.additions,
        deductions=body.deductions,
        gross=f"{gross:.2f}",
        net=f"{net:.2f}",
    )


@router.post("/{statement_id}")
def decide(statement_id: UUID, body: Decision, ctx=Depends(employee_write)):
    db, m = ctx
    row = (
        db.query(PayStatement)
        .filter_by(organization_id=m.organization_id, id=statement_id)
        .first()
    )
    if not row or (m.role not in STAFF_ROLES and row.recipient_id != m.user_id):
        raise HTTPException(404, "Statement unavailable.")
    if body.action not in _actions(row, m):
        raise HTTPException(403, "This decision is unavailable.")
    if (
        body.revision != row.revision
        or not _people(db, m.organization_id)
        .filter(Employee.id == row.employee_id, Employee.user_id == row.recipient_id)
        .first()
    ):
        raise HTTPException(409, "Statement or employee changed. Refresh payroll.")
    if body.action == "publish":
        author = (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=m.organization_id,
                user_id=row.author_id,
                status="active",
            )
            .first()
        )
        if not author or author.role not in STAFF_ROLES:
            raise HTTPException(
                409, "Return the statement for preparation by active HR staff."
            )
        active_employee(db, m.organization_id, row.author_id)
        values = {
            k: row.history[-1][k]
            for k in ("base", "additions", "deductions", "gross", "net")
        }
        return _record(db, m, row, "published", reason=body.reason, **values)
    return _record(
        db,
        m,
        row,
        "returned" if body.action == "return" else "disputed",
        reason=body.reason,
    )
