"""Tenant membership and serialized writes for employee self-service."""

from app.auth.dependencies import get_current_user_id
from app.models.organization import Employee, OrganizationMembership
from app.routes.organizations import _get_org_and_membership
from database import get_db
from fastapi import Depends, HTTPException
from sqlalchemy import false, update


def active_employee(db, org, uid):
    emp = (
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
            Employee.user_id == uid,
            Employee.status != "inactive",
            OrganizationMembership.status == "active",
        )
        .first()
    )
    if not emp:
        raise HTTPException(403, "An active employee record is required.")
    return emp


def employee_context(org_id: str, uid=Depends(get_current_user_id), db=Depends(get_db)):
    _, member = _get_org_and_membership(db, org_id, uid)
    active_employee(db, member.organization_id, member.user_id)
    return db, member


def employee_write(ctx=Depends(employee_context)):
    db, member = ctx
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(Employee).where(false()).values(status=Employee.status))
    _, member = _get_org_and_membership(
        db, str(member.organization_id), str(member.user_id), lock_org=True
    )
    active_employee(db, member.organization_id, member.user_id)
    return db, member
