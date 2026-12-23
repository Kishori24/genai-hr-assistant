from uuid import UUID

from app.models.organization import Employee, OrganizationMembership
from app.models.reporting import ReportingLine
from app.routes.employee_context import employee_context, employee_write
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/reporting", tags=["Employees"]
)


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manager_id: UUID | None
    expected_manager_id: UUID | None


def _people(db, org):
    return (
        db.query(Employee)
        .join(
            OrganizationMembership,
            (
                (Employee.membership_id == OrganizationMembership.id)
                & (Employee.organization_id == OrganizationMembership.organization_id)
                & (Employee.user_id == OrganizationMembership.user_id)
            ),
        )
        .filter(
            Employee.organization_id == org,
            Employee.status != "inactive",
            OrganizationMembership.status == "active",
        )
    )


def _links(db, org):
    return dict(
        db.query(ReportingLine.employee_id, ReportingLine.manager_id)
        .filter_by(organization_id=org)
        .all()
    )


@router.get("")
def chart(ctx=Depends(employee_context)):
    db, m = ctx
    links = _links(db, m.organization_id)
    people = (
        _people(db, m.organization_id).order_by(Employee.full_name, Employee.id).all()
    )
    ids = {person.id for person in people}
    return {
        "editable": m.role in STAFF_ROLES,
        "people": [
            {
                "id": p.id,
                "name": p.full_name,
                "title": p.job_title,
                "department": p.department,
                "manager_id": links.get(p.id) if links.get(p.id) in ids else None,
            }
            for p in people
        ],
    }


@router.post("/{employee_id}")
def assign(employee_id: UUID, body: Assignment, ctx=Depends(employee_write)):
    db, m = ctx
    if m.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")
    org = m.organization_id
    manager = body.manager_id
    targets = {employee_id, manager} - {None}
    if _people(db, org).filter(Employee.id.in_(targets)).count() != len(targets):
        raise HTTPException(404, "Active employee not found.")
    links = _links(db, org)
    if links.get(employee_id) != body.expected_manager_id:
        raise HTTPException(409, "Reporting line changed. Refresh the chart.")
    seen = {employee_id}
    current = manager
    while current is not None:
        if current in seen:
            raise HTTPException(409, "That assignment would create a reporting cycle.")
        seen.add(current)
        current = links.get(current)
    if links.get(employee_id) == manager:
        return {"changed": False}
    line = db.get(ReportingLine, (org, employee_id))
    if not manager:
        db.delete(line)
    elif line:
        line.manager_id = manager
    else:
        db.add(
            ReportingLine(
                organization_id=org, employee_id=employee_id, manager_id=manager
            )
        )
    _record_audit(
        db,
        org,
        m.user_id,
        "employee.manager_changed",
        "employee",
        str(employee_id),
        {"manager_id": str(manager) if manager else None},
    )
    db.commit()
    return {"changed": True}
