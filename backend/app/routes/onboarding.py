"""Employee onboarding checklists and progress tracking (Phase 3 completion)."""

from datetime import date, timedelta, timezone
from typing import Literal
from uuid import UUID

from app.models.onboarding import OnboardingPlan, OnboardingTask
from app.models.organization import Employee, utcnow_naive
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/onboarding", tags=["Onboarding"]
)

_DEFAULT_TASKS = (
    ("Verify identity documents & upload to HR Vault", "hr", 0),
    ("Provision email, SSO, and work equipment", "hr", 0),
    ("Read and acknowledge Employee Handbook", "employee", 3),
    ("Complete Day-1 HR induction meeting", "hr", 2),
    ("Align on 30-60-90 day goals with manager", "manager", 7),
)


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    title: str = Field(default="New Hire Onboarding", min_length=2, max_length=160)
    start_date: date | None = None
    include_defaults: bool = True


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=200)
    owner_role: Literal["hr", "employee", "manager"] = "hr"
    due_date: date | None = None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=1)
    status: Literal["open", "in_progress", "completed"]


def _serialize_plan(
    plan: OnboardingPlan, emp_name: str, tasks: list[OnboardingTask]
) -> dict:
    done = sum(1 for t in tasks if t.status == "completed")
    return {
        "id": plan.id,
        "employee_id": plan.employee_id,
        "employee_name": emp_name,
        "title": plan.title,
        "start_date": plan.start_date,
        "status": plan.status,
        "completed_tasks": done,
        "total_tasks": len(tasks),
        "created_at": plan.created_at.replace(tzinfo=timezone.utc),
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "owner_role": t.owner_role,
                "status": t.status,
                "due_date": t.due_date,
                "revision": t.revision,
                "completed_at": (
                    t.completed_at.replace(tzinfo=timezone.utc)
                    if t.completed_at
                    else None
                ),
            }
            for t in tasks
        ],
    }


@router.get("")
def list_onboarding(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES

    from app.models.reporting import ReportingLine

    managed_emp_ids = {
        eid
        for (eid,) in db.query(ReportingLine.employee_id).filter_by(
            organization_id=org, manager_id=my_emp.id
        )
    }

    query = (
        db.query(OnboardingPlan, Employee.full_name)
        .join(
            Employee,
            (OnboardingPlan.employee_id == Employee.id)
            & (OnboardingPlan.organization_id == Employee.organization_id),
        )
        .filter(OnboardingPlan.organization_id == org)
    )
    if not is_staff:
        allowed_emps = [my_emp.id, *managed_emp_ids]
        query = query.filter(OnboardingPlan.employee_id.in_(allowed_emps))
    plans = query.order_by(OnboardingPlan.created_at.desc()).all()

    plan_ids = [p.id for p, _ in plans]
    tasks_by_plan: dict = {pid: [] for pid in plan_ids}
    if plan_ids:
        for task in (
            db.query(OnboardingTask)
            .filter(
                OnboardingTask.organization_id == org,
                OnboardingTask.plan_id.in_(plan_ids),
            )
            .order_by(
                OnboardingTask.due_date.asc().nullslast(),
                OnboardingTask.created_at.asc(),
            )
            .all()
        ):
            tasks_by_plan[task.plan_id].append(task)

    people = (
        [
            {"id": e.id, "name": e.full_name}
            for e in db.query(Employee)
            .filter_by(organization_id=org, status="active")
            .order_by(Employee.full_name)
            .all()
        ]
        if is_staff
        else []
    )
    items = []
    for p, name in plans:
        row = _serialize_plan(p, name, tasks_by_plan[p.id])
        row["is_manager"] = p.employee_id in managed_emp_ids
        items.append(row)
    return {
        "staff": is_staff,
        "people": people,
        "items": items,
    }


@router.post("", status_code=201)
def create_plan(body: PlanCreate, ctx=Depends(employee_write)):
    return build_plan(body, *ctx)


def build_plan(body, db, member, plan_id=None):
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    org = member.organization_id
    emp = (
        db.query(Employee)
        .filter_by(organization_id=org, id=body.employee_id, status="active")
        .first()
    )
    if not emp:
        raise HTTPException(404, "Active employee not found.")

    base_date = body.start_date or date.today()
    plan = OnboardingPlan(
        id=plan_id,
        organization_id=org,
        employee_id=emp.id,
        title=body.title.strip(),
        start_date=base_date,
        status="active",
    )
    db.add(plan)
    db.flush()

    created_tasks: list[OnboardingTask] = []
    if body.include_defaults:
        for t_title, owner_role, offset in _DEFAULT_TASKS:
            t = OnboardingTask(
                organization_id=org,
                plan_id=plan.id,
                title=t_title,
                owner_role=owner_role,
                due_date=base_date + timedelta(days=offset),
            )
            db.add(t)
            created_tasks.append(t)

    _record_audit(
        db,
        org,
        member.user_id,
        "onboarding.created",
        "onboarding_plan",
        str(plan.id),
        {"employee_id": str(emp.id), "tasks_created": len(created_tasks)},
    )
    db.commit()
    db.refresh(plan)
    return _serialize_plan(plan, emp.full_name, created_tasks)


@router.post("/{plan_id}/tasks", status_code=201)
def add_task(plan_id: UUID, body: TaskCreate, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    org = member.organization_id
    plan = db.query(OnboardingPlan).filter_by(organization_id=org, id=plan_id).first()
    if not plan:
        raise HTTPException(404, "Onboarding plan not found.")
    task = OnboardingTask(
        organization_id=org,
        plan_id=plan.id,
        title=body.title.strip(),
        owner_role=body.owner_role,
        due_date=body.due_date,
    )
    db.add(task)
    db.flush()
    plan.status = "active"
    _record_audit(
        db,
        org,
        member.user_id,
        "onboarding.task_added",
        "onboarding_task",
        str(task.id),
        {
            "plan_id": str(plan.id),
            "owner_role": task.owner_role,
            "plan_status": plan.status,
        },
    )
    db.commit()
    db.refresh(task)
    return {
        "id": task.id,
        "title": task.title,
        "owner_role": task.owner_role,
        "status": task.status,
        "due_date": task.due_date,
        "revision": task.revision,
    }


@router.patch("/{plan_id}/tasks/{task_id}")
def update_task(
    plan_id: UUID, task_id: UUID, body: TaskUpdate, ctx=Depends(employee_write)
):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES
    plan = db.query(OnboardingPlan).filter_by(organization_id=org, id=plan_id).first()
    if not plan:
        raise HTTPException(404, "Onboarding plan not found.")

    from app.models.reporting import ReportingLine

    is_manager = bool(
        db.query(ReportingLine.employee_id)
        .filter_by(
            organization_id=org, employee_id=plan.employee_id, manager_id=my_emp.id
        )
        .first()
    )
    is_owner_emp = plan.employee_id == my_emp.id
    if not is_staff and not is_owner_emp and not is_manager:
        raise HTTPException(404, "Onboarding plan not found.")
    task = (
        db.query(OnboardingTask)
        .filter_by(organization_id=org, plan_id=plan_id, id=task_id)
        .first()
    )
    if not task:
        raise HTTPException(404, "Onboarding task not found.")
    allowed = (
        is_staff
        or (is_owner_emp and task.owner_role == "employee")
        or (is_manager and task.owner_role == "manager")
    )
    if not allowed:
        raise HTTPException(403, "You are not authorized to update this task.")
    if task.revision != body.expected_revision:
        raise HTTPException(409, "Task was updated elsewhere. Refresh and retry.")

    task.status = body.status
    task.completed_at = utcnow_naive() if body.status == "completed" else None
    task.revision += 1

    db.flush()
    remaining = (
        db.query(OnboardingTask)
        .filter(
            OnboardingTask.organization_id == org,
            OnboardingTask.plan_id == plan_id,
            OnboardingTask.status != "completed",
        )
        .count()
    )
    plan.status = "completed" if remaining == 0 else "active"
    _record_audit(
        db,
        org,
        member.user_id,
        "onboarding.task_updated",
        "onboarding_task",
        str(task.id),
        {"status": task.status, "plan_status": plan.status, "revision": task.revision},
    )
    db.commit()
    return {
        "id": task.id,
        "status": task.status,
        "revision": task.revision,
        "plan_status": plan.status,
    }


@router.delete("/{plan_id}", status_code=204)
def delete_plan(plan_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    plan = (
        db.query(OnboardingPlan)
        .filter_by(organization_id=member.organization_id, id=plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(404, "Onboarding plan not found.")
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "onboarding.deleted",
        "onboarding_plan",
        str(plan.id),
        {},
    )
    db.delete(plan)
    db.commit()
