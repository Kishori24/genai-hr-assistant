import hmac
import json
import logging
import uuid
from typing import Optional

from app.auth.dependencies import get_current_user_id
from app.models.candidate import Candidate
from app.models.job_application import JobApplication, JobApplicationStatus
from app.models.job_interview import JobInterview
from app.models.job_requisition import JobRequisition, JobRequisitionStatus
from app.models.organization import Organization, utcnow_naive
from app.models.user import User
from app.routes.job_interviews import INTERVIEW_APPLICATION_JOIN, candidate_schedule
from app.routes.jobs import (
    SLUG_RE,
    _serialize_public_job,
    _serialize_public_org,
    _user_names_map,
    _validate_public_org_slug,
)
from app.routes.organizations import (
    STAFF_ROLES,
    _get_org_and_membership,
    _lock_organization,
    _lock_user,
    _parse_uuid,
    _record_audit,
)
from app.schemas.job_application import (
    CONSENT_VERSION,
    EXCLUDED_PRIVATE_FIELDS,
    SHARED_FIELD_KEYS,
    ApplicationPreviewResponse,
    ApplicationStageTransitionRequest,
    ApplicationStatusLiteral,
    JobApplicationCreate,
    MyApplicationListResponse,
    MyApplicationResponse,
    MyApplicationSummary,
    SharedProfilePreview,
    StaffApplicationJobOption,
    StaffApplicationListResponse,
    StaffApplicationResponse,
)
from config import settings
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

careers_applications_router = APIRouter(
    prefix="/api/v1/careers", tags=["Job Applications"]
)
my_applications_router = APIRouter(
    prefix="/api/v1/applications", tags=["Job Applications"]
)
org_applications_router = APIRouter(
    prefix="/api/v1/organizations", tags=["Recruitment"]
)
logger = logging.getLogger(__name__)

ALL_APPLICATION_STATUSES = [s.value for s in JobApplicationStatus]
APPLICATION_JOB_JOIN = and_(
    JobRequisition.organization_id == JobApplication.organization_id,
    JobRequisition.id == JobApplication.job_requisition_id,
)
ALLOWED_STAGE_TRANSITIONS: dict[str, str] = {
    JobApplicationStatus.APPLIED.value: JobApplicationStatus.SCREENING.value,
    JobApplicationStatus.SCREENING.value: JobApplicationStatus.SHORTLIST_REVIEW.value,
}


def _build_consent_text(org_name: str) -> str:
    return (
        f"I have reviewed the fields above and consent to share this information with "
        f"{org_name} solely for evaluating my application. Private fields such as my phone "
        f"number, bio, resume files/text, external links, AI scores, and mock interviews are not shared."
    )


def _shared_profile(user: User, candidate: Optional[Candidate]) -> SharedProfilePreview:
    return SharedProfilePreview(
        full_name=user.full_name,
        email=user.email,
        skills=list(candidate.skills or []) if candidate else [],
        experience_years=int(candidate.experience_years or 0) if candidate else 0,
        education=candidate.education if candidate else None,
        location=candidate.location if candidate else None,
    )


def _preview_token(
    user: User,
    org: Organization,
    job: JobRequisition,
    profile: SharedProfilePreview,
    ready: bool,
) -> str:
    # Bind the exact disclosure to its recipient and applicant without echoing PII in the token.
    payload = json.dumps(
        [
            "job-application-preview",
            str(user.id),
            str(org.id),
            str(job.id),
            job.revision,
            CONSENT_VERSION,
            _build_consent_text(org.name),
            ready,
            profile.model_dump(),
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hmac.new(
        settings.JWT_SECRET_KEY.encode(), payload.encode(), "sha256"
    ).hexdigest()


def _lookup_job_by_ref(
    db: Session,
    org_id: uuid.UUID,
    job_ref: str,
    populate: bool = False,
) -> Optional[JobRequisition]:
    raw_ref = job_ref.strip()
    try:
        ref_uuid = uuid.UUID(raw_ref)
    except (ValueError, TypeError):
        ref_uuid = None

    query = db.query(JobRequisition).filter(JobRequisition.organization_id == org_id)
    if ref_uuid is not None:
        query = query.filter(JobRequisition.id == ref_uuid)
    elif SLUG_RE.match(raw_ref.lower()):
        query = query.filter(JobRequisition.slug == raw_ref.lower())
    else:
        return None

    if populate:
        query = query.populate_existing()
    return query.first()


def _resolve_public_open_job(
    db: Session,
    org_id: uuid.UUID,
    job_ref: str,
    populate: bool = False,
) -> JobRequisition:
    """Return a published job or raise 404 (unpublished/unknown) / 409 (previously published & closed)."""
    job = _lookup_job_by_ref(db, org_id, job_ref, populate=populate)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
        )
    if job.status == JobRequisitionStatus.PUBLISHED.value:
        return job
    if job.status == JobRequisitionStatus.CLOSED.value and job.published_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job opening is closed and is no longer accepting applications.",
        )
    # Never disclose draft, pending_approval, changes_requested, approved, or never-published rows.
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
    )


def _serialize_my_application(
    app_row: JobApplication,
    job: JobRequisition,
    org: Organization,
) -> MyApplicationResponse:
    return MyApplicationResponse(
        id=app_row.id,
        organization_name=org.name,
        organization_slug=org.slug,
        job_slug=job.slug,
        job_title=job.title,
        job_department=job.department,
        job_location=job.location,
        job_status=job.status,  # type: ignore[arg-type]
        applicant_full_name=app_row.applicant_full_name,
        applicant_email=app_row.applicant_email,
        skills=list(app_row.skills or []),
        experience_years=app_row.experience_years,
        education=app_row.education,
        location=app_row.location,
        cover_note=app_row.cover_note,
        shared_fields=list(app_row.shared_fields or []),
        consent_version=app_row.consent_version,
        consented_at=app_row.consented_at,
        status=app_row.status,  # type: ignore[arg-type]
        status_updated_at=app_row.status_updated_at,
        created_at=app_row.created_at,
        updated_at=app_row.updated_at,
    )


def _serialize_staff_application(
    app_row: JobApplication,
    job: JobRequisition,
    names: dict[uuid.UUID, str],
    actor_id: uuid.UUID,
    scheduled: Optional[JobInterview] = None,
) -> StaffApplicationResponse:
    next_stage = ALLOWED_STAGE_TRANSITIONS.get(app_row.status)
    allowed = (
        app_row.status == JobApplicationStatus.SHORTLIST_REVIEW.value
        and app_row.applicant_user_id != actor_id
        and (
            app_row.applicant_user_id is not None
            or app_row.consent_version.startswith("hr-v1.")
        )
    )
    return StaffApplicationResponse(
        can_manage_interviews=allowed,
        scheduled_interview=(
            candidate_schedule(scheduled) if allowed and scheduled else None
        ),
        assigned_to_me=bool(
            allowed and scheduled and scheduled.interviewer_user_id == actor_id
        ),
        id=app_row.id,
        organization_id=app_row.organization_id,
        job_requisition_id=app_row.job_requisition_id,
        job_title=job.title,
        job_department=job.department,
        job_location=job.location,
        job_slug=job.slug,
        job_status=job.status,  # type: ignore[arg-type]
        applicant_full_name=app_row.applicant_full_name,
        applicant_email=app_row.applicant_email,
        skills=list(app_row.skills or []),
        experience_years=app_row.experience_years,
        education=app_row.education,
        location=app_row.location,
        cover_note=app_row.cover_note,
        shared_fields=list(app_row.shared_fields or []),
        consent_version=app_row.consent_version,
        consented_at=app_row.consented_at,
        status=app_row.status,  # type: ignore[arg-type]
        revision=app_row.revision,
        next_status=next_stage,  # type: ignore[arg-type]
        status_updated_by_name=(
            names.get(app_row.status_updated_by_user_id)
            if app_row.status_updated_by_user_id
            else None
        ),
        status_updated_at=app_row.status_updated_at,
        created_at=app_row.created_at,
        updated_at=app_row.updated_at,
    )


# ---------------------------------------------------------------------------
# Authenticated Candidate Application Preview & Submission
# ---------------------------------------------------------------------------


@careers_applications_router.get(
    "/{org_slug}/jobs/{job_ref}/apply-preview",
    response_model=ApplicationPreviewResponse,
)
def preview_job_application(
    org_slug: str,
    job_ref: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    normalized_slug = _validate_public_org_slug(org_slug)
    org = (
        db.query(Organization)
        .filter(
            Organization.slug == normalized_slug,
            Organization.is_active.is_(True),
        )
        .first()
    )
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
        )

    job = _resolve_public_open_job(db, org.id, job_ref)
    user_uuid = _parse_uuid(current_user_id, "Authentication required")
    user = db.query(User).filter(User.id == user_uuid, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    candidate = db.query(Candidate).filter(Candidate.user_id == user.id).first()
    existing = (
        db.query(JobApplication)
        .filter(
            JobApplication.organization_id == org.id,
            JobApplication.job_requisition_id == job.id,
            JobApplication.applicant_user_id == user.id,
        )
        .first()
    )

    preview = _shared_profile(user, candidate)

    return ApplicationPreviewResponse(
        organization=_serialize_public_org(org),
        job=_serialize_public_job(job),
        profile_ready=candidate is not None,
        already_applied=existing is not None,
        existing_application=(
            MyApplicationSummary(
                id=existing.id,
                status=existing.status,  # type: ignore[arg-type]
                created_at=existing.created_at,
                updated_at=existing.updated_at,
            )
            if existing is not None
            else None
        ),
        shared_preview=preview,
        preview_token=_preview_token(user, org, job, preview, candidate is not None),
        excluded_fields=list(EXCLUDED_PRIVATE_FIELDS),
        consent_version=CONSENT_VERSION,
        consent_text=_build_consent_text(org.name),
    )


@careers_applications_router.post(
    "/{org_slug}/jobs/{job_ref}/applications",
    response_model=MyApplicationResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_job_application(
    org_slug: str,
    job_ref: str,
    body: JobApplicationCreate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    normalized_slug = _validate_public_org_slug(org_slug)
    org_row = (
        db.query(Organization.id)
        .filter(
            Organization.slug == normalized_slug,
            Organization.is_active.is_(True),
        )
        .first()
    )
    if not org_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
        )

    org_id = org_row[0]
    user_uuid = _parse_uuid(current_user_id, "Authentication required")

    # Follow global lock order (user -> org) so concurrent account deletion,
    # job close, and duplicate application submissions serialize without deadlocks.
    user = _lock_user(db, user_uuid)
    if not user or not user.is_active:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    org = _lock_organization(db, org_id)
    if not org or not org.is_active:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
        )

    # Fresh published check after acquiring org lock (serialized with close_job_requisition).
    job = _resolve_public_open_job(db, org.id, job_ref, populate=True)

    candidate = (
        db.query(Candidate)
        .filter(Candidate.user_id == user.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not candidate:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complete your candidate profile before applying for this opening.",
        )

    existing = (
        db.query(JobApplication.id)
        .filter(
            JobApplication.organization_id == org.id,
            JobApplication.job_requisition_id == job.id,
            JobApplication.applicant_user_id == user.id,
        )
        .first()
    )
    if existing:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already applied for this opening.",
        )

    profile = _shared_profile(user, candidate)
    if not hmac.compare_digest(
        body.preview_token, _preview_token(user, org, job, profile, True)
    ):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your application preview changed. Review the updated information and consent again.",
        )

    now = utcnow_naive()
    shared_fields = list(SHARED_FIELD_KEYS)
    if body.cover_note:
        shared_fields.append("cover_note")

    application = JobApplication(
        organization_id=org.id,
        job_requisition_id=job.id,
        applicant_user_id=user.id,
        applicant_full_name=profile.full_name,
        applicant_email=profile.email,
        skills=profile.skills,
        experience_years=profile.experience_years,
        education=profile.education,
        location=profile.location,
        cover_note=body.cover_note,
        consent_given=True,
        consent_version=body.consent_version,
        shared_fields=shared_fields,
        consented_at=now,
        status=JobApplicationStatus.APPLIED.value,
        revision=1,
        created_at=now,
        updated_at=now,
    )

    try:
        with db.begin_nested():
            db.add(application)
            db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already applied for this opening.",
        )

    # Audit log intentionally excludes personal applicant data.
    _record_audit(
        db,
        org.id,
        None,
        "job_application.submitted",
        "job_application",
        str(application.id),
        {
            "job_requisition_id": str(job.id),
            "job_slug": job.slug,
            "job_title": job.title,
            "status": application.status,
            "consent_version": application.consent_version,
            "shared_fields": shared_fields,
        },
    )
    # Account deletion can remove the snapshot immediately after commit.
    response = _serialize_my_application(application, job, org)
    job_id = job.id
    db.commit()
    logger.info(
        "Job application submitted: %s for job %s in org %s",
        response.id,
        job_id,
        org_id,
    )
    return response


# ---------------------------------------------------------------------------
# Account-Scoped Candidate "My Applications"
# ---------------------------------------------------------------------------


@my_applications_router.get("/me", response_model=MyApplicationListResponse)
def list_my_applications(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    user_uuid = _parse_uuid(current_user_id, "Authentication required")
    base_q = (
        db.query(JobApplication, JobRequisition, Organization)
        .join(JobRequisition, APPLICATION_JOB_JOIN)
        .join(Organization, Organization.id == JobApplication.organization_id)
        .filter(JobApplication.applicant_user_id == user_uuid)
    )
    total = int(base_q.count())
    rows = (
        base_q.order_by(JobApplication.created_at.desc(), JobApplication.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    items = {row.id: _serialize_my_application(row, job, org) for row, job, org in rows}
    if items:
        schedules = (
            db.query(JobInterview)
            .join(JobApplication, INTERVIEW_APPLICATION_JOIN)
            .filter(
                JobApplication.applicant_user_id == user_uuid,
                JobApplication.id.in_(items.keys()),
            )
            .order_by(JobInterview.created_at.desc(), JobInterview.id.desc())
        )
        for schedule in schedules:
            items[schedule.application_id].interviews.append(
                candidate_schedule(schedule)
            )
    return MyApplicationListResponse(items=list(items.values()), total=total)


# ---------------------------------------------------------------------------
# Tenant-Scoped Staff Review Queue (owner / admin / hr)
# ---------------------------------------------------------------------------


@org_applications_router.get(
    "/{org_id}/applications",
    response_model=StaffApplicationListResponse,
)
def list_org_applications(
    org_id: str,
    job_id: Optional[str] = Query(default=None),
    status_filter: Optional[ApplicationStatusLiteral] = Query(
        default=None, alias="status"
    ),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )

    job_uuid: Optional[uuid.UUID] = None
    if job_id is not None and job_id.strip():
        job_uuid = _parse_uuid(job_id.strip(), "Job requisition not found")
        job_exists = (
            db.query(JobRequisition.id)
            .filter(
                JobRequisition.id == job_uuid,
                JobRequisition.organization_id == org.id,
            )
            .first()
        )
        if not job_exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Job requisition not found",
            )

    counts_q = (
        db.query(JobApplication.status, func.count(JobApplication.id))
        .join(JobRequisition, APPLICATION_JOB_JOIN)
        .filter(JobApplication.organization_id == org.id)
    )
    if job_uuid is not None:
        counts_q = counts_q.filter(JobApplication.job_requisition_id == job_uuid)
    counts_raw = dict(counts_q.group_by(JobApplication.status).all())
    status_counts = {st: int(counts_raw.get(st, 0)) for st in ALL_APPLICATION_STATUSES}

    job_rows = (
        db.query(
            JobRequisition.id,
            JobRequisition.title,
            JobRequisition.slug,
            JobRequisition.status,
            func.count(JobApplication.id),
        )
        .join(JobApplication, APPLICATION_JOB_JOIN)
        .filter(
            JobRequisition.organization_id == org.id,
            JobApplication.organization_id == org.id,
        )
        .group_by(
            JobRequisition.id,
            JobRequisition.title,
            JobRequisition.slug,
            JobRequisition.status,
        )
        .order_by(JobRequisition.title.asc(), JobRequisition.id.asc())
        .all()
    )
    jobs = [
        StaffApplicationJobOption(
            id=jid,
            title=jtitle,
            slug=jslug,
            status=jstatus,  # type: ignore[arg-type]
            application_count=int(cnt),
        )
        for jid, jtitle, jslug, jstatus, cnt in job_rows
    ]

    query = (
        db.query(JobApplication, JobRequisition)
        .join(JobRequisition, APPLICATION_JOB_JOIN)
        .filter(JobApplication.organization_id == org.id)
    )
    if job_uuid is not None:
        query = query.filter(JobApplication.job_requisition_id == job_uuid)
    if status_filter is not None:
        query = query.filter(JobApplication.status == status_filter)

    total = int(query.count())
    rows = (
        query.order_by(JobApplication.created_at.desc(), JobApplication.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    updater_ids = {
        app_row.status_updated_by_user_id
        for app_row, _ in rows
        if app_row.status_updated_by_user_id is not None
    }
    names = _user_names_map(db, updater_ids)
    scheduled = {
        item.application_id: item
        for item in db.query(JobInterview).filter(
            JobInterview.organization_id == org.id,
            JobInterview.application_id.in_([row.id for row, _ in rows]),
            JobInterview.status == "scheduled",
        )
    }
    return StaffApplicationListResponse(
        items=[
            _serialize_staff_application(
                row, job, names, actor.user_id, scheduled.get(row.id)
            )
            for row, job in rows
        ],
        total=total,
        status_counts=status_counts,
        jobs=jobs,
    )


@org_applications_router.get(
    "/{org_id}/applications/{application_id}",
    response_model=StaffApplicationResponse,
)
def get_org_application(
    org_id: str,
    application_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    app_uuid = _parse_uuid(application_id, "Application not found")
    row = (
        db.query(JobApplication, JobRequisition)
        .join(JobRequisition, APPLICATION_JOB_JOIN)
        .filter(
            JobApplication.id == app_uuid,
            JobApplication.organization_id == org.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )
    app_row, job = row
    uids = (
        {app_row.status_updated_by_user_id}
        if app_row.status_updated_by_user_id
        else set()
    )
    scheduled = (
        db.query(JobInterview)
        .filter_by(
            organization_id=org.id,
            application_id=app_row.id,
            status="scheduled",
        )
        .first()
    )
    return _serialize_staff_application(
        app_row, job, _user_names_map(db, uids), actor.user_id, scheduled
    )


@org_applications_router.post(
    "/{org_id}/applications/{application_id}/stage",
    response_model=StaffApplicationResponse,
)
def transition_application_stage(
    org_id: str,
    application_id: str,
    body: ApplicationStageTransitionRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db,
        org_id,
        current_user_id,
        allowed_roles=STAFF_ROLES,
        lock_org=True,
    )
    app_uuid = _parse_uuid(application_id, "Application not found")
    row = (
        db.query(JobApplication, JobRequisition)
        .join(JobRequisition, APPLICATION_JOB_JOIN)
        .filter(
            JobApplication.id == app_uuid,
            JobApplication.organization_id == org.id,
        )
        .populate_existing()
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )
    app_row, job = row

    if (
        app_row.applicant_user_id == actor.user_id
        or db.query(User.id)
        .filter_by(id=actor.user_id, email=app_row.applicant_email)
        .first()
    ):
        raise HTTPException(403, "You cannot review your own application.")
    if app_row.revision != body.expected_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This application changed before you could update it "
                f"(expected revision {body.expected_revision}, current revision {app_row.revision}). "
                "Refresh and review the latest stage before trying again."
            ),
        )

    expected_next = ALLOWED_STAGE_TRANSITIONS.get(app_row.status)
    if expected_next != body.status:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot move application from {app_row.status} to {body.status}. "
                "Human review advances strictly Applied -> Screening -> Shortlist Review."
            ),
        )

    now = utcnow_naive()
    prev_status = app_row.status
    res = db.execute(
        update(JobApplication)
        .where(
            JobApplication.id == app_row.id,
            JobApplication.organization_id == org.id,
            JobApplication.job_requisition_id == job.id,
            JobApplication.status == prev_status,
            JobApplication.revision == body.expected_revision,
        )
        .values(
            status=body.status,
            revision=JobApplication.revision + 1,
            status_updated_by_user_id=actor.user_id,
            status_updated_at=now,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This application changed while updating its stage. Refresh and try again.",
        )

    # Audit log records only transition metadata, never applicant PII.
    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_application.stage_changed",
        "job_application",
        str(app_row.id),
        {
            "job_requisition_id": str(job.id),
            "from_status": prev_status,
            "to_status": body.status,
            "from_revision": body.expected_revision,
            "to_revision": body.expected_revision + 1,
        },
    )
    db.refresh(app_row)
    uids = (
        {app_row.status_updated_by_user_id}
        if app_row.status_updated_by_user_id
        else set()
    )
    response = _serialize_staff_application(
        app_row, job, _user_names_map(db, uids), actor.user_id
    )
    db.commit()
    return response
