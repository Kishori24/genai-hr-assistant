"""Internal announcements (targeting, pinning, read acks) and departments hierarchy routes."""

from datetime import timezone
from typing import Literal
from uuid import UUID

from app.models.org_ops import Announcement, AnnouncementRead, Department
from app.models.organization import Employee
from app.models.user import User
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func

announcements_router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/announcements", tags=["Announcements"]
)
departments_router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/departments", tags=["Departments"]
)


def _visible_to_member(ann: Announcement, role: str, emp_dept: str | None) -> bool:
    if role in STAFF_ROLES:
        return True
    if ann.audience == "staff":
        return False
    if (
        ann.department
        and (emp_dept or "").strip().lower() != ann.department.strip().lower()
    ):
        return False
    return True


class AnnouncementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=160)
    body: str = Field(min_length=5, max_length=6000)
    priority: Literal["normal", "important", "urgent"] = "normal"
    audience: Literal["all", "staff", "employees"] = "all"
    department: str | None = Field(default=None, max_length=100)
    pinned: bool = False

    @field_validator("title", "body")
    @classmethod
    def _clean(cls, v: str) -> str:
        c = v.strip()
        if not c:
            raise ValueError("Cannot be blank.")
        return c


class AnnouncementPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pinned: bool | None = None
    priority: Literal["normal", "important", "urgent"] | None = None


@announcements_router.get("")
def list_announcements(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES

    rows = (
        db.query(Announcement)
        .filter_by(organization_id=org)
        .order_by(Announcement.pinned.desc(), Announcement.created_at.desc())
        .all()
    )
    visible = [a for a in rows if _visible_to_member(a, member.role, my_emp.department)]
    ann_ids = [a.id for a in visible]

    my_reads = set()
    read_counts: dict = {}
    if ann_ids:
        my_reads = {
            r.announcement_id
            for r in db.query(AnnouncementRead.announcement_id).filter(
                AnnouncementRead.organization_id == org,
                AnnouncementRead.user_id == member.user_id,
                AnnouncementRead.announcement_id.in_(ann_ids),
            )
        }
        if is_staff:
            read_counts = dict(
                db.query(
                    AnnouncementRead.announcement_id, func.count(AnnouncementRead.id)
                )
                .filter(
                    AnnouncementRead.organization_id == org,
                    AnnouncementRead.announcement_id.in_(ann_ids),
                )
                .group_by(AnnouncementRead.announcement_id)
                .all()
            )
    author_ids = list({a.author_user_id for a in visible if a.author_user_id})
    authors = (
        {
            uid: name
            for uid, name in db.query(User.id, User.full_name)
            .filter(User.id.in_(author_ids))
            .all()
        }
        if author_ids
        else {}
    )
    return {
        "staff": is_staff,
        "unread_count": sum(1 for a in visible if a.id not in my_reads),
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "body": a.body,
                "priority": a.priority,
                "audience": a.audience,
                "department": a.department,
                "pinned": a.pinned,
                "author_name": authors.get(a.author_user_id, "HR Team"),
                "read": a.id in my_reads,
                "read_count": read_counts.get(a.id, 0) if is_staff else None,
                "created_at": a.created_at.replace(tzinfo=timezone.utc),
            }
            for a in visible
        ],
    }


@announcements_router.post("", status_code=201)
def create_announcement(body: AnnouncementCreate, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required to publish announcements.")
    org = member.organization_id
    dept = (
        body.department.strip() if body.department and body.department.strip() else None
    )
    ann = Announcement(
        organization_id=org,
        author_user_id=member.user_id,
        title=body.title,
        body=body.body,
        priority=body.priority,
        audience=body.audience,
        department=dept,
        pinned=body.pinned,
    )
    db.add(ann)
    db.flush()
    _record_audit(
        db,
        org,
        member.user_id,
        "announcement.published",
        "announcement",
        str(ann.id),
        {
            "priority": ann.priority,
            "audience": ann.audience,
            "pinned": ann.pinned,
            "has_department": bool(dept),
        },
    )
    db.commit()
    db.refresh(ann)
    return {
        "id": ann.id,
        "title": ann.title,
        "pinned": ann.pinned,
        "priority": ann.priority,
    }


@announcements_router.post("/{announcement_id}/read")
def acknowledge_announcement(announcement_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    ann = (
        db.query(Announcement)
        .filter_by(organization_id=org, id=announcement_id)
        .first()
    )
    if not ann or not _visible_to_member(ann, member.role, my_emp.department):
        raise HTTPException(404, "Announcement not found.")
    existing = (
        db.query(AnnouncementRead)
        .filter_by(announcement_id=ann.id, user_id=member.user_id)
        .first()
    )
    if not existing:
        db.add(
            AnnouncementRead(
                organization_id=org, announcement_id=ann.id, user_id=member.user_id
            )
        )
        db.commit()
    return {"read": True}


@announcements_router.patch("/{announcement_id}")
def patch_announcement(
    announcement_id: UUID, body: AnnouncementPatch, ctx=Depends(employee_write)
):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    org = member.organization_id
    ann = (
        db.query(Announcement)
        .filter_by(organization_id=org, id=announcement_id)
        .first()
    )
    if not ann:
        raise HTTPException(404, "Announcement not found.")
    if body.pinned is not None:
        ann.pinned = body.pinned
    if body.priority is not None:
        ann.priority = body.priority
    _record_audit(
        db,
        org,
        member.user_id,
        "announcement.updated",
        "announcement",
        str(ann.id),
        {"pinned": ann.pinned, "priority": ann.priority},
    )
    db.commit()
    return {"id": ann.id, "pinned": ann.pinned, "priority": ann.priority}


@announcements_router.delete("/{announcement_id}", status_code=204)
def delete_announcement(announcement_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    ann = (
        db.query(Announcement)
        .filter_by(organization_id=member.organization_id, id=announcement_id)
        .first()
    )
    if not ann:
        raise HTTPException(404, "Announcement not found.")
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "announcement.deleted",
        "announcement",
        str(ann.id),
        {},
    )
    db.delete(ann)
    db.commit()


# ---------------------------------------------------------------------------
# Departments hierarchy
# ---------------------------------------------------------------------------


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    code: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=400)
    parent_id: UUID | None = None
    manager_employee_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        c = v.strip()
        if len(c) < 2:
            raise ValueError("Department name is too short.")
        return c


class DepartmentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=100)
    code: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=400)
    parent_id: UUID | None = None
    manager_employee_id: UUID | None = None


def _check_no_cycle(db, org_id: UUID, dept_id: UUID, candidate_parent_id: UUID | None):
    cur = candidate_parent_id
    visited = {dept_id}
    while cur is not None:
        if cur in visited:
            raise HTTPException(422, "Department hierarchy cannot contain a cycle.")
        visited.add(cur)
        parent_row = (
            db.query(Department.parent_id)
            .filter_by(organization_id=org_id, id=cur)
            .first()
        )
        if not parent_row:
            raise HTTPException(404, "Parent department not found.")
        cur = parent_row[0]


@departments_router.get("")
def list_departments(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    is_staff = member.role in STAFF_ROLES
    depts = (
        db.query(Department)
        .filter_by(organization_id=org)
        .order_by(Department.name)
        .all()
    )
    emps = db.query(Employee).filter_by(organization_id=org, status="active").all()
    emp_names = {e.id: e.full_name for e in emps}
    dept_counts: dict[str, int] = {}
    for e in emps:
        if e.department:
            key = e.department.strip().lower()
            dept_counts[key] = dept_counts.get(key, 0) + 1
    dept_names = {d.id: d.name for d in depts}
    return {
        "staff": is_staff,
        "people": (
            [
                {"id": e.id, "name": e.full_name}
                for e in sorted(emps, key=lambda x: x.full_name)
            ]
            if is_staff
            else []
        ),
        "items": [
            {
                "id": d.id,
                "name": d.name,
                "code": d.code,
                "description": d.description,
                "parent_id": d.parent_id,
                "parent_name": dept_names.get(d.parent_id) if d.parent_id else None,
                "manager_employee_id": d.manager_employee_id,
                "manager_name": (
                    emp_names.get(d.manager_employee_id)
                    if d.manager_employee_id
                    else None
                ),
                "headcount": dept_counts.get(d.name.strip().lower(), 0),
            }
            for d in depts
        ],
    }


@departments_router.post("", status_code=201)
def create_department(body: DepartmentCreate, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    org = member.organization_id
    dup = (
        db.query(Department)
        .filter(
            Department.organization_id == org,
            func.lower(Department.name) == body.name.lower(),
        )
        .first()
    )
    if dup:
        raise HTTPException(409, "A department with this name already exists.")
    if body.parent_id is not None:
        if (
            not db.query(Department.id)
            .filter_by(organization_id=org, id=body.parent_id)
            .first()
        ):
            raise HTTPException(404, "Parent department not found.")
    if body.manager_employee_id is not None:
        if (
            not db.query(Employee.id)
            .filter_by(
                organization_id=org, id=body.manager_employee_id, status="active"
            )
            .first()
        ):
            raise HTTPException(404, "Manager employee not found.")
    dept = Department(
        organization_id=org,
        name=body.name,
        code=body.code.strip().upper() if body.code and body.code.strip() else None,
        description=(
            body.description.strip()
            if body.description and body.description.strip()
            else None
        ),
        parent_id=body.parent_id,
        manager_employee_id=body.manager_employee_id,
    )
    db.add(dept)
    db.flush()
    _record_audit(
        db,
        org,
        member.user_id,
        "department.created",
        "department",
        str(dept.id),
        {"name": dept.name, "has_parent": bool(dept.parent_id)},
    )
    db.commit()
    db.refresh(dept)
    return {
        "id": dept.id,
        "name": dept.name,
        "code": dept.code,
        "parent_id": dept.parent_id,
    }


@departments_router.patch("/{dept_id}")
def update_department(
    dept_id: UUID, body: DepartmentPatch, ctx=Depends(employee_write)
):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    org = member.organization_id
    dept = db.query(Department).filter_by(organization_id=org, id=dept_id).first()
    if not dept:
        raise HTTPException(404, "Department not found.")
    if body.name is not None:
        clean = body.name.strip()
        dup = (
            db.query(Department)
            .filter(
                Department.organization_id == org,
                func.lower(Department.name) == clean.lower(),
                Department.id != dept.id,
            )
            .first()
        )
        if dup:
            raise HTTPException(409, "Another department already uses that name.")
        dept.name = clean
    if "code" in body.model_fields_set:
        dept.code = (
            body.code.strip().upper() if body.code and body.code.strip() else None
        )
    if "description" in body.model_fields_set:
        dept.description = (
            body.description.strip()
            if body.description and body.description.strip()
            else None
        )
    if "parent_id" in body.model_fields_set:
        _check_no_cycle(db, org, dept.id, body.parent_id)
        dept.parent_id = body.parent_id
    if "manager_employee_id" in body.model_fields_set:
        if body.manager_employee_id is not None:
            if (
                not db.query(Employee.id)
                .filter_by(
                    organization_id=org, id=body.manager_employee_id, status="active"
                )
                .first()
            ):
                raise HTTPException(404, "Manager employee not found.")
        dept.manager_employee_id = body.manager_employee_id
    _record_audit(
        db,
        org,
        member.user_id,
        "department.updated",
        "department",
        str(dept.id),
        {"name": dept.name},
    )
    db.commit()
    return {"id": dept.id, "name": dept.name, "parent_id": dept.parent_id}


@departments_router.delete("/{dept_id}", status_code=204)
def delete_department(dept_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    dept = (
        db.query(Department)
        .filter_by(organization_id=member.organization_id, id=dept_id)
        .first()
    )
    if not dept:
        raise HTTPException(404, "Department not found.")
    # Reparent children safely before deletion (consistent across SQLite & PG).
    db.query(Department).filter_by(
        organization_id=member.organization_id, parent_id=dept.id
    ).update({Department.parent_id: dept.parent_id}, synchronize_session=False)
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "department.deleted",
        "department",
        str(dept.id),
        {},
    )
    db.delete(dept)
    db.commit()
