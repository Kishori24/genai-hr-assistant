"""Human hiring interviews. Personal mock interviews never enter these queries."""

from datetime import timedelta, timezone
from uuid import UUID

from app.auth.dependencies import get_current_user_id
from app.models.job_application import JobApplication, JobApplicationStatus
from app.models.job_interview import (
    MAX_DURATION_MINUTES,
    InterviewScorecard,
    JobInterview,
)
from app.models.job_requisition import JobRequisition
from app.models.offer import Offer
from app.models.organization import (
    MembershipStatus,
    OrganizationMembership,
    utcnow_naive,
)
from app.models.user import User
from app.routes.organizations import (
    STAFF_ROLES,
    _get_org_and_membership,
    _lock_user,
    _parse_uuid,
    _record_audit,
)
from app.schemas.job_interview import (
    CandidateInterview,
    InterviewChange,
    InterviewCompletion,
    InterviewerOption,
    InterviewPanel,
    InterviewSchedule,
    Scorecard,
    StaffInterview,
)
from database import get_db
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, false, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/applications/{application_id}/interviews",
    tags=["Recruitment"],
)
INTERVIEW_APPLICATION_JOIN = and_(
    JobInterview.organization_id == JobApplication.organization_id,
    JobInterview.application_id == JobApplication.id,
)


def candidate_schedule(row: JobInterview) -> CandidateInterview:
    return CandidateInterview(
        status=row.status,
        starts_at=row.starts_at.replace(tzinfo=timezone.utc),
        duration_minutes=row.duration_minutes,
        meeting_details=row.meeting_details,
    )


def _staff_interview(row, name, card=None) -> StaffInterview:
    return StaffInterview(
        **candidate_schedule(row).model_dump(),
        id=row.id,
        revision=row.revision,
        interviewer_user_id=row.interviewer_user_id,
        interviewer_name=name,
        scorecard=Scorecard.model_validate(card) if card is not None else None,
    )


def _application(db, org_id, app_id, actor_id):
    row = (
        db.query(JobApplication)
        .join(
            JobRequisition,
            and_(
                JobRequisition.organization_id == JobApplication.organization_id,
                JobRequisition.id == JobApplication.job_requisition_id,
            ),
        )
        .filter(JobApplication.organization_id == org_id, JobApplication.id == app_id)
        .populate_existing()
        .first()
    )
    if not row:
        raise HTTPException(404, "Application not found")
    if row.applicant_user_id == actor_id or (
        row.applicant_user_id is None
        and db.query(User.id).filter_by(id=actor_id, email=row.applicant_email).first()
    ):
        raise HTTPException(
            403, "You cannot manage interviews for your own application."
        )
    if (
        not row.consent_given
        or row.status != JobApplicationStatus.SHORTLIST_REVIEW.value
        or (not row.applicant_user_id and not row.consent_version.startswith("hr-v1."))
    ):
        raise HTTPException(
            409, "Interviews require a shortlisted, consented applicant."
        )
    return row


def _eligible(db, application):
    return (
        db.query(User.id, User.full_name, OrganizationMembership.role)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .filter(
            OrganizationMembership.organization_id == application.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            OrganizationMembership.role.in_(STAFF_ROLES),
            User.is_active.is_(True),
            User.id != application.applicant_user_id,
            User.email != application.applicant_email,
        )
    )


@router.get("", response_model=InterviewPanel)
def list_interviews(
    org_id: str,
    application_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    application = _application(db, org.id, _parse_uuid(application_id), actor.user_id)
    options = _eligible(db, application).order_by(User.full_name, User.id).all()
    rows = (
        db.query(JobInterview, User.full_name, InterviewScorecard)
        .outerjoin(User, User.id == JobInterview.interviewer_user_id)
        .outerjoin(
            InterviewScorecard,
            and_(
                InterviewScorecard.organization_id == JobInterview.organization_id,
                InterviewScorecard.interview_id == JobInterview.id,
            ),
        )
        .filter(
            JobInterview.organization_id == org.id,
            JobInterview.application_id == application.id,
        )
        .order_by(JobInterview.created_at.desc(), JobInterview.id.desc())
        .all()
    )
    return InterviewPanel(
        application_revision=application.revision,
        interviewers=[
            InterviewerOption(user_id=uid, full_name=name, role=role)
            for uid, name, role in options
        ],
        items=[_staff_interview(*row) for row in rows],
    )


def _lock_application(db, org_id, application_id, uid, interviewer_id=None):
    # Validate scope before locking any users. The second read under the tenant
    # lock is authoritative, including a demotion while waiting for a calendar.
    org, actor = _get_org_and_membership(db, org_id, uid, allowed_roles=STAFF_ROLES)
    app_id = _parse_uuid(application_id)
    application = _application(db, org.id, app_id, actor.user_id)
    applicant_id = application.applicant_user_id
    users = {actor.user_id, applicant_id} - {None}
    if interviewer_id:
        if not _eligible(db, application).filter(User.id == interviewer_id).first():
            raise HTTPException(
                409, "Select an active staff interviewer for this organization."
            )
        users.add(interviewer_id)

    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE. Reserve its writer before fresh checks
        # without changing a row, including when there is no interview yet.
        db.execute(
            update(JobInterview).where(false()).values(revision=JobInterview.revision)
        )
    for user_id in sorted(users):
        user = _lock_user(db, user_id)
        if not user or not user.is_active:
            if user_id == actor.user_id:
                raise HTTPException(401, "Invalid user")
            raise HTTPException(
                409, "A participant is unavailable. Refresh the application."
            )
    org, actor = _get_org_and_membership(
        db, org_id, uid, allowed_roles=STAFF_ROLES, lock_org=True
    )
    application = _application(db, org.id, app_id, actor.user_id)
    if application.applicant_user_id != applicant_id:
        raise HTTPException(409, "Application changed. Refresh and try again.")
    return application, actor


def _scheduled(db, application, interview_id, revision):
    row = (
        db.query(JobInterview)
        .filter(
            JobInterview.organization_id == application.organization_id,
            JobInterview.application_id == application.id,
            JobInterview.id == _parse_uuid(interview_id),
        )
        .populate_existing()
        .first()
    )
    if not row:
        raise HTTPException(404, "Interview not found")
    if row.status != "scheduled" or row.revision != revision:
        raise HTTPException(
            409, "Interview changed. Refresh and review its current status."
        )
    return row


def _check_availability(db, application, body, starts_at, exclude_id):
    # Both calendars are locked across tenants. Check either participant in
    # either capacity, returning only a generic conflict to the scheduling org.
    participants = (application.applicant_user_id, body.interviewer_user_id)
    try:
        end = starts_at + timedelta(minutes=body.duration_minutes)
    except OverflowError as exc:
        raise HTTPException(422, "Date outside supported range.") from exc
    slots = (
        db.query(JobInterview.starts_at, JobInterview.duration_minutes)
        .join(JobApplication, INTERVIEW_APPLICATION_JOIN)
        .filter(
            JobInterview.status == "scheduled",
            JobInterview.id != exclude_id,
            JobInterview.starts_at
            > starts_at - timedelta(minutes=MAX_DURATION_MINUTES),
            JobInterview.starts_at < end,
            or_(
                JobInterview.interviewer_user_id.in_(participants),
                JobApplication.applicant_user_id.in_(participants),
                (JobApplication.organization_id == application.organization_id)
                & (JobApplication.applicant_email == application.applicant_email),
            ),
        )
    )
    if any(start + timedelta(minutes=minutes) > starts_at for start, minutes in slots):
        raise HTTPException(409, "This time is unavailable. Choose another time.")


def _save(db, actor, row, action, card=None):
    try:
        db.flush()
        _record_audit(
            db,
            row.organization_id,
            actor.user_id,
            f"job_interview.{action}",
            "job_interview",
            str(row.id),
            {
                "application_id": str(row.application_id),
                "revision": row.revision,
                "status": row.status,
            },
        )
        name = (
            db.query(User.full_name).filter(User.id == row.interviewer_user_id).scalar()
        )
        response = _staff_interview(row, name, card)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "Interview changed. Refresh before trying again."
        ) from exc
    return response


def _book(db, org_id, application_id, uid, body, interview_id=None):
    application, actor = _lock_application(
        db, org_id, application_id, uid, body.interviewer_user_id
    )
    if (
        db.query(Offer)
        .filter_by(
            organization_id=application.organization_id, application_id=application.id
        )
        .filter(Offer.status.in_(["review", "issued", "accepted"]))
        .first()
    ):
        raise HTTPException(
            409, "Resolve the current offer before scheduling a new interview."
        )
    if (
        not _eligible(db, application)
        .filter(User.id == body.interviewer_user_id)
        .first()
    ):
        raise HTTPException(
            409, "Select an active staff interviewer for this organization."
        )
    starts_at = body.starts_at.replace(tzinfo=None)  # schema normalizes to UTC
    if starts_at <= utcnow_naive():
        raise HTTPException(422, "Choose a future interview time.")
    if interview_id:
        row = _scheduled(db, application, interview_id, body.expected_revision)
        row.revision += 1
        action = "rescheduled"
    else:
        if application.revision != body.expected_revision:
            raise HTTPException(409, "Application changed. Refresh before scheduling.")
        if (
            db.query(JobInterview.id)
            .filter_by(
                organization_id=application.organization_id,
                application_id=application.id,
                status="scheduled",
            )
            .first()
        ):
            raise HTTPException(
                409, "Reschedule or cancel the existing interview first."
            )
        application.revision += 1
        row = JobInterview(
            organization_id=application.organization_id, application_id=application.id
        )
        action = "scheduled"
    _check_availability(db, application, body, starts_at, row.id)
    row.starts_at = starts_at
    row.duration_minutes = body.duration_minutes
    row.meeting_details = body.meeting_details
    row.interviewer_user_id = body.interviewer_user_id
    db.add(row)
    return _save(db, actor, row, action)


@router.post("", response_model=StaffInterview, status_code=201)
def schedule_interview(
    org_id: str,
    application_id: str,
    body: InterviewSchedule,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    return _book(db, org_id, application_id, current_user_id, body)


@router.post("/{interview_id}/reschedule", response_model=StaffInterview)
def reschedule_interview(
    org_id: str,
    application_id: str,
    interview_id: str,
    body: InterviewSchedule,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    return _book(db, org_id, application_id, current_user_id, body, interview_id)


@router.post("/{interview_id}/cancel", response_model=StaffInterview)
def cancel_interview(
    org_id: str,
    application_id: str,
    interview_id: str,
    body: InterviewChange,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    application, actor = _lock_application(db, org_id, application_id, current_user_id)
    row = _scheduled(db, application, interview_id, body.expected_revision)
    row.status = "cancelled"
    row.revision += 1
    return _save(db, actor, row, "cancelled")


@router.post("/{interview_id}/complete", response_model=StaffInterview)
def complete_interview(
    org_id: str,
    application_id: str,
    interview_id: str,
    body: InterviewCompletion,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    application, actor = _lock_application(db, org_id, application_id, current_user_id)
    row = _scheduled(db, application, interview_id, body.expected_revision)
    if row.interviewer_user_id != actor.user_id:
        raise HTTPException(
            403, "Only the assigned interviewer can submit a scorecard."
        )
    if row.starts_at > utcnow_naive():
        raise HTTPException(
            409, "Wait until the scheduled start to complete this interview."
        )
    card = InterviewScorecard(
        organization_id=row.organization_id,
        interview_id=row.id,
        **body.scorecard.model_dump(),
    )
    db.add(card)
    row.status = "completed"
    row.revision += 1
    return _save(db, actor, row, "completed", card)
