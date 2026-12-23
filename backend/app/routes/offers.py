"""Human hiring decisions. No AI or notification dispatch in these transactions."""

from datetime import date
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from app.auth.dependencies import get_current_user_id
from app.models import JobApplication, JobInterview, JobRequisition, Offer
from app.models.onboarding import OnboardingPlan
from app.models.organization import Employee, OrganizationMembership, utcnow_naive
from app.routes.employee_context import active_employee, employee_context
from app.routes.job_interviews import _application, _lock_application
from app.routes.onboarding import PlanCreate, build_plan
from app.routes.organizations import (
    ADMIN_ROLES,
    STAFF_ROLES,
    _lock_organization,
    _lock_user,
    _record_audit,
)
from database import get_db
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import false, or_, update

router = APIRouter(prefix="/api/v1", tags=["Offers"])
STAFF = "/organizations/{org_id}/applications/{application_id}/offer"
MINE = "/applications/me/{application_id}/offer"


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(strict=True, ge=0)


class Proposal(Decision):
    terms: str = Field(min_length=20, max_length=12000, pattern=r"^[^\x00]+$")
    starts_on: date
    respond_by: date


def _view(row):
    if not row:
        return None
    state = row.status
    if state == "issued" and row.respond_by < utcnow_naive().date():
        state = "expired"
    return dict(
        status=state,
        revision=row.revision,
        terms=row.terms,
        starts_on=row.starts_on,
        respond_by=row.respond_by,
    )


def _save(db, row, uid, state):
    row.status = state
    row.revision += 1
    _record_audit(
        db,
        row.organization_id,
        uid,
        "offer." + state,
        "job_offer",
        str(row.application_id),
        {"revision": row.revision},
    )
    result = _view(row)
    db.commit()
    return result


def _current(db, app, expected=None):
    row = (
        db.query(Offer)
        .filter_by(organization_id=app.organization_id, application_id=app.id)
        .populate_existing()
        .first()
    )
    if expected is not None and expected != (row.revision if row else 0):
        raise HTTPException(
            409, "Offer changed. Refresh and review the latest version."
        )
    return row


def _check_interviews(db, app):
    interviews = db.query(JobInterview).filter_by(
        organization_id=app.organization_id, application_id=app.id
    )
    if (
        interviews.filter_by(status="scheduled").first()
        or not interviews.filter_by(status="completed").first()
    ):
        raise HTTPException(
            409,
            "Complete at least one human interview and resolve outstanding rounds first.",
        )


@router.get(STAFF)
def staff_offer(application_id: UUID, ctx=Depends(employee_context)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Recruitment access required.")
    app = _application(db, member.organization_id, application_id, member.user_id)
    row = _current(db, app)
    onboarding = None
    if row and row.status == "accepted":
        employee = _employee(db, app)
        plan = db.get(OnboardingPlan, _plan_id(app))
        onboarding = "invite" if not employee else "ready"
        if (
            plan
            and plan.organization_id == app.organization_id
            and employee
            and plan.employee_id == employee.id
        ):
            onboarding = plan.status
    return {
        "offer": _view(row),
        "onboarding": onboarding,
        "can_issue": bool(
            row
            and row.author_id
            and member.role in ADMIN_ROLES
            and member.user_id != row.author_id
        ),
    }


@router.post(STAFF)
def propose(
    org_id: str,
    application_id: str,
    body: Proposal,
    uid=Depends(get_current_user_id),
    db=Depends(get_db),
):
    app, actor = _lock_application(db, org_id, application_id, uid)
    active_employee(db, app.organization_id, actor.user_id)
    _check_interviews(db, app)
    if not utcnow_naive().date() <= body.respond_by < body.starts_on:
        raise HTTPException(
            422, "Set a response deadline from today and a later start date."
        )
    row = _current(db, app, body.expected_revision)
    if row and row.status not in ("returned", "withdrawn"):
        raise HTTPException(
            409, "Return or withdraw the outstanding offer before replacing it."
        )
    if not row:
        row = Offer(
            organization_id=app.organization_id, application_id=app.id, revision=0
        )
        db.add(row)
    row.terms, row.author_id = body.terms, actor.user_id
    row.respond_by, row.starts_on = body.respond_by, body.starts_on
    return _save(db, row, actor.user_id, "review")


def _employee(db, app):
    return (
        db.query(Employee)
        .join(
            OrganizationMembership,
            (Employee.organization_id == OrganizationMembership.organization_id)
            & (Employee.membership_id == OrganizationMembership.id)
            & (Employee.user_id == OrganizationMembership.user_id),
        )
        .filter(
            Employee.organization_id == app.organization_id,
            (
                Employee.user_id == app.applicant_user_id
                if app.applicant_user_id
                else (Employee.email == app.applicant_email)
                & (Employee.user_id.isnot(None))
                & (OrganizationMembership.user_id == Employee.user_id)
            ),
            Employee.status == "active",
            OrganizationMembership.status == "active",
        )
        .first()
    )


def _plan_id(app):
    return uuid5(
        NAMESPACE_URL, f"orgix:offer-onboarding:{app.organization_id}:{app.id}"
    )


@router.post(STAFF + "/onboard")
def onboard(
    org_id: str,
    application_id: str,
    body: Decision,
    uid=Depends(get_current_user_id),
    db=Depends(get_db),
):
    app, actor = _lock_application(db, org_id, application_id, uid)
    active_employee(db, app.organization_id, actor.user_id)
    row = _current(db, app, body.expected_revision)
    if not row or row.status != "accepted":
        raise HTTPException(409, "The candidate must accept first.")
    employee = _employee(db, app)
    if not employee:
        raise HTTPException(
            409, "Invite the candidate and wait for them to join this organization."
        )
    plan_id = _plan_id(app)
    existing = db.get(OnboardingPlan, plan_id)
    if existing:
        if (
            existing.organization_id != app.organization_id
            or existing.employee_id != employee.id
        ):
            raise HTTPException(409, "Onboarding assignment changed. Refer to HR.")
        return {"id": existing.id}
    if (
        db.query(OnboardingPlan)
        .filter_by(
            organization_id=app.organization_id,
            employee_id=employee.id,
            status="active",
        )
        .first()
    ):
        raise HTTPException(
            409, "An active checklist already exists for this employee."
        )
    if row.starts_on.year >= 9999:
        raise HTTPException(409, "Start date is outside the supported calendar.")
    return build_plan(
        PlanCreate(employee_id=employee.id, start_date=row.starts_on),
        db,
        actor,
        plan_id,
    )


@router.post(STAFF + "/response-link")
def response_link(application_id: UUID, body: Decision, ctx=Depends(employee_context)):
    from datetime import timedelta

    from app.auth.jwt import create_access_token

    db, m = ctx
    if m.role not in ADMIN_ROLES:
        raise HTTPException(403, "Administrator required.")
    app = _application(db, m.organization_id, application_id, m.user_id)
    row = _current(db, app, body.expected_revision)
    if not row or _view(row)["status"] != "issued":
        raise HTTPException(409, "No active issued offer.")
    token = create_access_token(
        {
            "type": "offer_response",
            "org": str(m.organization_id),
            "application": str(application_id),
            "revision": row.revision,
        },
        timedelta(hours=24),
    )
    _record_audit(
        db,
        m.organization_id,
        m.user_id,
        "offer.response_link",
        "job_offer",
        str(application_id),
        {"revision": row.revision},
    )
    db.commit()
    return {"token": token}


class Reply(BaseModel):
    token: str = Field(min_length=20, max_length=2048)
    decision: Literal["accept", "decline"] | None = None


@router.post("/offer-response")
def offer_response(body: Reply, db=Depends(get_db)):
    from app.auth.jwt import decode_token

    payload = decode_token(body.token)
    if not payload or payload.get("type") != "offer_response":
        raise HTTPException(403, "Offer link invalid or expired.")
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(Offer).where(false()).values(revision=Offer.revision))
    org = _lock_organization(db, UUID(payload["org"]))
    if not org or not org.is_active:
        raise HTTPException(404, "Offer unavailable.")
    row = (
        db.query(Offer)
        .filter_by(organization_id=org.id, application_id=UUID(payload["application"]))
        .with_for_update()
        .first()
    )
    if (
        not row
        or row.revision != payload["revision"]
        or _view(row)["status"] != "issued"
    ):
        raise HTTPException(409, "Offer expired, updated or already answered.")
    if not body.decision:
        return _view(row)
    return _save(db, row, None, "accepted" if body.decision == "accept" else "declined")


@router.post(STAFF + "/{action}")
def review(
    org_id: str,
    application_id: str,
    action: Literal["issue", "return", "withdraw"],
    body: Decision,
    uid=Depends(get_current_user_id),
    db=Depends(get_db),
):
    app, actor = _lock_application(db, org_id, application_id, uid)
    active_employee(db, app.organization_id, actor.user_id)
    if actor.role not in ADMIN_ROLES:
        raise HTTPException(403, "Administrator review required.")
    row = _current(db, app, body.expected_revision)
    if not row or row.status != ("issued" if action == "withdraw" else "review"):
        raise HTTPException(409, "Offer is not in the required state.")
    if action == "issue":
        if not row.author_id or row.author_id == actor.user_id:
            raise HTTPException(403, "A different administrator must issue the offer.")
        author = (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=app.organization_id,
                user_id=row.author_id,
                status="active",
            )
            .first()
        )
        if not author or author.role not in STAFF_ROLES:
            raise HTTPException(
                409, "Return this offer for review by an authorized author."
            )
        active_employee(db, app.organization_id, row.author_id)
        _check_interviews(db, app)
        now = utcnow_naive().date()
        if row.respond_by < now:
            raise HTTPException(409, "Return the offer for an updated deadline.")
        job = (
            db.query(JobRequisition)
            .filter_by(organization_id=app.organization_id, id=app.job_requisition_id)
            .one()
        )
        reserved = (
            db.query(Offer)
            .join(
                JobApplication,
                (JobApplication.id == Offer.application_id)
                & (JobApplication.organization_id == Offer.organization_id),
            )
            .filter(
                Offer.organization_id == app.organization_id,
                JobApplication.job_requisition_id == job.id,
                or_(
                    Offer.status == "accepted",
                    (Offer.status == "issued") & (Offer.respond_by >= now),
                ),
            )
            .count()
        )
        if reserved >= job.headcount:
            raise HTTPException(409, "All approved positions are reserved.")
    return _save(
        db,
        row,
        actor.user_id,
        {"issue": "issued", "withdraw": "withdrawn", "return": "returned"}[action],
    )


def _mine(db, application_id, uid):
    row = (
        db.query(Offer)
        .join(
            JobApplication,
            (JobApplication.id == Offer.application_id)
            & (JobApplication.organization_id == Offer.organization_id),
        )
        .filter(
            JobApplication.applicant_user_id == UUID(str(uid)),
            Offer.application_id == application_id,
            Offer.status.in_(["issued", "accepted", "declined", "withdrawn"]),
        )
        .populate_existing()
        .first()
    )
    if not row:
        return None
    return row


@router.get(MINE)
def my_offer(
    application_id: UUID, uid=Depends(get_current_user_id), db=Depends(get_db)
):
    row = _mine(db, application_id, uid)
    return {"offer": _view(row)}


@router.post(MINE + "/{action}")
def respond(
    application_id: UUID,
    action: Literal["accept", "decline"],
    body: Decision,
    uid=Depends(get_current_user_id),
    db=Depends(get_db),
):
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(Offer).where(false()).values(revision=Offer.revision))
    actor = _lock_user(db, UUID(str(uid)))
    if not actor or not actor.is_active:
        raise HTTPException(401, "Inactive account.")
    row = _mine(db, application_id, uid)
    if not row:
        raise HTTPException(404, "Offer unavailable.")
    org = _lock_organization(db, row.organization_id)
    row = _mine(db, application_id, uid)
    if not org or not org.is_active or not row:
        raise HTTPException(404, "Offer unavailable.")
    if row.revision != body.expected_revision or _view(row)["status"] != "issued":
        raise HTTPException(409, "Offer expired or changed. Refresh and review again.")
    return _save(db, row, None, "accepted" if action == "accept" else "declined")
