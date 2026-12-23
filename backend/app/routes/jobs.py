import logging
import re
import secrets
import uuid
from typing import Optional

from app.auth import dependencies as access
from app.auth.dependencies import get_current_user_id
from app.models.job_requisition import JobRequisition, JobRequisitionStatus
from app.models.organization import Organization, utcnow_naive
from app.models.user import User
from app.routes.organizations import (
    ADMIN_ROLES,
    STAFF_ROLES,
    _get_org_and_membership,
    _parse_uuid,
    _record_audit,
)
from app.schemas.job_requisition import (
    EmploymentTypeLiteral,
    JobRequestChangesRequest,
    JobRequisitionCreate,
    JobRequisitionListResponse,
    JobRequisitionResponse,
    JobRequisitionUpdate,
    JobReviewNoteRequest,
    JobStatusLiteral,
    JobTransitionRequest,
    PublicCareersBoardResponse,
    PublicJobDetailResponse,
    PublicJobResponse,
    PublicOrganizationInfo,
    _validate_bounds,
)
from config import settings
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

org_jobs_router = APIRouter(prefix="/api/v1/organizations", tags=["Recruitment"])
careers_router = APIRouter(prefix="/api/v1/careers", tags=["Public Careers"])
logger = logging.getLogger(__name__)

ALL_JOB_STATUSES = [s.value for s in JobRequisitionStatus]
EDITABLE_STATUSES = [
    JobRequisitionStatus.DRAFT.value,
    JobRequisitionStatus.CHANGES_REQUESTED.value,
]
CLOSEABLE_STATUSES = [
    JobRequisitionStatus.APPROVED.value,
    JobRequisitionStatus.PUBLISHED.value,
]
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")


def _draft_slug() -> str:
    # Opaque placeholder slug prevents confidential working titles from leaking before publication.
    return f"draft-{secrets.token_hex(8)}"


def _slugify_job(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:72]
    if not base:
        base = "role"
    return f"{base}-{secrets.token_hex(4)}"


def _raise_status_conflict(message: str, job: JobRequisition) -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"{message} (current status: {job.status}, revision {job.revision}). Refresh and review the latest version.",
    )


def _raise_revision_conflict(
    expected_revision: int, current_revision: int, action: str
) -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"This requisition changed before you could {action} it "
            f"(expected revision {expected_revision}, current revision {current_revision}). "
            "Refresh and review the latest version before trying again."
        ),
    )


def _raise_stale_update_conflict(action: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"This requisition changed while trying to {action} it. "
            "Refresh and review the latest version before trying again."
        ),
    )


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_careers_board_url(org_slug: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/#careers/{org_slug}"


def build_public_job_url(org_slug: str, job_slug: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/#careers/{org_slug}/{job_slug}"


def _user_names_map(db: Session, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    rows = db.query(User.id, User.full_name).filter(User.id.in_(user_ids)).all()
    return {uid: name for uid, name in rows}


def _serialize_job(
    job: JobRequisition,
    org_slug: str,
    names: dict[uuid.UUID, str],
) -> JobRequisitionResponse:
    public_url = (
        build_public_job_url(org_slug, job.slug)
        if job.status == JobRequisitionStatus.PUBLISHED.value
        else None
    )
    return JobRequisitionResponse(
        id=job.id,
        organization_id=job.organization_id,
        organization_slug=org_slug,
        slug=job.slug,
        title=job.title,
        department=job.department,
        description=job.description,
        skills=list(job.skills or []),
        headcount=job.headcount,
        location=job.location,
        employment_type=job.employment_type,  # type: ignore[arg-type]
        experience_level=job.experience_level,  # type: ignore[arg-type]
        experience_min_years=job.experience_min_years,
        experience_max_years=job.experience_max_years,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        status=job.status,  # type: ignore[arg-type]
        revision=job.revision,
        review_notes=job.review_notes,
        created_by_user_id=job.created_by_user_id,
        created_by_name=(
            names.get(job.created_by_user_id) if job.created_by_user_id else None
        ),
        submitted_by_name=(
            names.get(job.submitted_by_user_id) if job.submitted_by_user_id else None
        ),
        reviewed_by_name=(
            names.get(job.reviewed_by_user_id) if job.reviewed_by_user_id else None
        ),
        published_by_name=(
            names.get(job.published_by_user_id) if job.published_by_user_id else None
        ),
        closed_by_name=(
            names.get(job.closed_by_user_id) if job.closed_by_user_id else None
        ),
        submitted_at=job.submitted_at,
        reviewed_at=job.reviewed_at,
        published_at=job.published_at,
        closed_at=job.closed_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        public_url=public_url,
    )


def _serialize_job_single(
    db: Session, job: JobRequisition, org_slug: str
) -> JobRequisitionResponse:
    uids = {
        uid
        for uid in (
            job.created_by_user_id,
            job.submitted_by_user_id,
            job.reviewed_by_user_id,
            job.published_by_user_id,
            job.closed_by_user_id,
        )
        if uid is not None
    }
    return _serialize_job(job, org_slug, _user_names_map(db, uids))


def _serialize_public_job(job: JobRequisition) -> PublicJobResponse:
    return PublicJobResponse(
        slug=job.slug,
        title=job.title,
        department=job.department,
        description=job.description,
        skills=list(job.skills or []),
        headcount=job.headcount,
        location=job.location,
        employment_type=job.employment_type,  # type: ignore[arg-type]
        experience_level=job.experience_level,  # type: ignore[arg-type]
        experience_min_years=job.experience_min_years,
        experience_max_years=job.experience_max_years,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        published_at=job.published_at,
    )


def _serialize_public_org(org: Organization) -> PublicOrganizationInfo:
    return PublicOrganizationInfo(
        name=org.name,
        slug=org.slug,
        industry=org.industry,
        description=org.description,
    )


def _get_job_for_org(
    db: Session,
    org_id: uuid.UUID,
    job_id: str,
    populate: bool = False,
) -> JobRequisition:
    job_uuid = _parse_uuid(job_id, "Job requisition not found")
    query = db.query(JobRequisition).filter(
        JobRequisition.id == job_uuid,
        JobRequisition.organization_id == org_id,
    )
    if populate:
        query = query.populate_existing()
    job = query.first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job requisition not found"
        )
    return job


def _validate_public_org_slug(org_slug: str) -> str:
    normalized = org_slug.strip().lower()
    if not SLUG_RE.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Careers page not found"
        )
    return normalized


# ---------------------------------------------------------------------------
# Tenant-scoped Recruitment Endpoints (owner / admin / hr)
# ---------------------------------------------------------------------------


@org_jobs_router.post(
    "/{org_id}/jobs",
    response_model=JobRequisitionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_job_requisition(
    org_id: str,
    body: JobRequisitionCreate,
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
    now = utcnow_naive()
    job = JobRequisition(
        organization_id=org.id,
        slug=_draft_slug(),
        title=body.title,
        department=body.department,
        description=body.description,
        skills=body.skills,
        headcount=body.headcount,
        location=body.location,
        employment_type=body.employment_type,
        experience_level=body.experience_level,
        experience_min_years=body.experience_min_years,
        experience_max_years=body.experience_max_years,
        salary_min=body.salary_min,
        salary_max=body.salary_max,
        salary_currency=body.salary_currency,
        status=JobRequisitionStatus.DRAFT.value,
        revision=1,
        created_by_user_id=actor.user_id,
        updated_by_user_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    for attempt in range(5):
        if attempt > 0:
            job.slug = _draft_slug()
        try:
            with db.begin_nested():
                db.add(job)
                db.flush()
            break
        except IntegrityError:
            if attempt == 4:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Unable to allocate a unique draft identifier. Please try again.",
                )

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.created",
        "job_requisition",
        str(job.id),
        {
            "title": job.title,
            "slug": job.slug,
            "status": job.status,
            "revision": job.revision,
            "employment_type": job.employment_type,
            "headcount": job.headcount,
        },
    )
    db.commit()
    db.refresh(job)
    logger.info(
        "Job requisition created: %s in org %s by %s", job.id, org.id, actor.user_id
    )
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.get("/{org_id}/jobs", response_model=JobRequisitionListResponse)
def list_job_requisitions(
    org_id: str,
    status_filter: Optional[JobStatusLiteral] = Query(default=None, alias="status"),
    employment_type: Optional[EmploymentTypeLiteral] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=120),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )

    counts_raw = dict(
        db.query(JobRequisition.status, func.count(JobRequisition.id))
        .filter(JobRequisition.organization_id == org.id)
        .group_by(JobRequisition.status)
        .all()
    )
    status_counts = {st: int(counts_raw.get(st, 0)) for st in ALL_JOB_STATUSES}

    dept_rows = (
        db.query(func.distinct(JobRequisition.department))
        .filter(
            JobRequisition.organization_id == org.id,
            JobRequisition.department.isnot(None),
            JobRequisition.department != "",
        )
        .order_by(JobRequisition.department.asc())
        .all()
    )
    departments = [row[0] for row in dept_rows if row[0]]

    query = db.query(JobRequisition).filter(JobRequisition.organization_id == org.id)
    if status_filter:
        query = query.filter(JobRequisition.status == status_filter)
    if employment_type:
        query = query.filter(JobRequisition.employment_type == employment_type)
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip().lower())}%"
        query = query.filter(
            or_(
                func.lower(JobRequisition.title).like(pattern, escape="\\"),
                func.lower(JobRequisition.location).like(pattern, escape="\\"),
                func.lower(func.coalesce(JobRequisition.department, "")).like(
                    pattern, escape="\\"
                ),
            )
        )

    total = int(query.count())
    items = (
        query.order_by(
            JobRequisition.updated_at.desc(),
            JobRequisition.created_at.desc(),
            JobRequisition.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )

    uids: set[uuid.UUID] = set()
    for job in items:
        for uid in (
            job.created_by_user_id,
            job.submitted_by_user_id,
            job.reviewed_by_user_id,
            job.published_by_user_id,
            job.closed_by_user_id,
        ):
            if uid is not None:
                uids.add(uid)
    names = _user_names_map(db, uids)

    return JobRequisitionListResponse(
        items=[_serialize_job(job, org.slug, names) for job in items],
        total=total,
        organization_slug=org.slug,
        careers_board_url=build_careers_board_url(org.slug),
        status_counts=status_counts,
        departments=departments,
    )


@org_jobs_router.get("/{org_id}/jobs/{job_id}", response_model=JobRequisitionResponse)
def get_job_requisition(
    org_id: str,
    job_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, _ = _get_org_and_membership(
        db, org_id, current_user_id, allowed_roles=STAFF_ROLES
    )
    job = _get_job_for_org(db, org.id, job_id)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.patch("/{org_id}/jobs/{job_id}", response_model=JobRequisitionResponse)
def update_job_requisition(
    org_id: str,
    job_id: str,
    body: JobRequisitionUpdate,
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
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status not in EDITABLE_STATUSES:
        _raise_status_conflict(
            "Only draft or changes-requested requisitions can be edited", job
        )
    if job.revision != body.expected_revision:
        _raise_revision_conflict(body.expected_revision, job.revision, "edit")

    changes = body.model_dump(exclude_unset=True)
    expected_revision = changes.pop("expected_revision")
    if not changes:
        return _serialize_job_single(db, job, org.slug)

    merged_exp_min = changes.get("experience_min_years", job.experience_min_years)
    merged_exp_max = changes.get("experience_max_years", job.experience_max_years)
    merged_sal_min = changes.get("salary_min", job.salary_min)
    merged_sal_max = changes.get("salary_max", job.salary_max)
    merged_currency = changes.get("salary_currency", job.salary_currency)
    try:
        _validate_bounds(
            merged_exp_min,
            merged_exp_max,
            merged_sal_min,
            merged_sal_max,
            merged_currency,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    now = utcnow_naive()
    values = {
        **changes,
        "revision": JobRequisition.revision + 1,
        "updated_by_user_id": actor.user_id,
        "updated_at": now,
    }
    updated = db.execute(
        update(JobRequisition)
        .where(
            JobRequisition.id == job.id,
            JobRequisition.organization_id == org.id,
            JobRequisition.status.in_(EDITABLE_STATUSES),
            JobRequisition.revision == expected_revision,
        )
        .values(**values)
    )
    if updated.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("edit")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.updated",
        "job_requisition",
        str(job.id),
        {
            "fields": sorted(changes.keys()),
            "status": job.status,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.post(
    "/{org_id}/jobs/{job_id}/submit", response_model=JobRequisitionResponse
)
def submit_job_requisition(
    org_id: str,
    job_id: str,
    body: JobTransitionRequest,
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
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status not in EDITABLE_STATUSES:
        _raise_status_conflict(
            "Only draft or changes-requested requisitions can be submitted for approval",
            job,
        )
    if job.revision != body.expected_revision:
        _raise_revision_conflict(body.expected_revision, job.revision, "submit")

    now = utcnow_naive()
    prev_status = job.status
    expected_revision = body.expected_revision
    res = db.execute(
        update(JobRequisition)
        .where(
            JobRequisition.id == job.id,
            JobRequisition.organization_id == org.id,
            JobRequisition.status.in_(EDITABLE_STATUSES),
            JobRequisition.revision == expected_revision,
        )
        .values(
            status=JobRequisitionStatus.PENDING_APPROVAL.value,
            revision=JobRequisition.revision + 1,
            submitted_by_user_id=actor.user_id,
            submitted_at=now,
            updated_by_user_id=actor.user_id,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("submit")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.submitted",
        "job_requisition",
        str(job.id),
        {
            "from_status": prev_status,
            "to_status": JobRequisitionStatus.PENDING_APPROVAL.value,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
            "title": job.title,
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.post(
    "/{org_id}/jobs/{job_id}/approve", response_model=JobRequisitionResponse
)
def approve_job_requisition(
    org_id: str,
    job_id: str,
    body: JobReviewNoteRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db,
        org_id,
        current_user_id,
        allowed_roles=ADMIN_ROLES,
        lock_org=True,
    )
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status != JobRequisitionStatus.PENDING_APPROVAL.value:
        _raise_status_conflict(
            "Only requisitions pending approval can be approved", job
        )
    if job.revision != body.expected_revision:
        _raise_revision_conflict(body.expected_revision, job.revision, "approve")

    now = utcnow_naive()
    note = body.note
    expected_revision = body.expected_revision
    res = db.execute(
        update(JobRequisition)
        .where(
            JobRequisition.id == job.id,
            JobRequisition.organization_id == org.id,
            JobRequisition.status == JobRequisitionStatus.PENDING_APPROVAL.value,
            JobRequisition.revision == expected_revision,
        )
        .values(
            status=JobRequisitionStatus.APPROVED.value,
            revision=JobRequisition.revision + 1,
            reviewed_by_user_id=actor.user_id,
            reviewed_at=now,
            review_notes=note,
            updated_by_user_id=actor.user_id,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("approve")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.approved",
        "job_requisition",
        str(job.id),
        {
            "from_status": JobRequisitionStatus.PENDING_APPROVAL.value,
            "to_status": JobRequisitionStatus.APPROVED.value,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
            "title": job.title,
            "has_note": bool(note),
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.post(
    "/{org_id}/jobs/{job_id}/request-changes", response_model=JobRequisitionResponse
)
def request_job_changes(
    org_id: str,
    job_id: str,
    body: JobRequestChangesRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db,
        org_id,
        current_user_id,
        allowed_roles=ADMIN_ROLES,
        lock_org=True,
    )
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status != JobRequisitionStatus.PENDING_APPROVAL.value:
        _raise_status_conflict(
            "Only requisitions pending approval can be returned for edits", job
        )
    if job.revision != body.expected_revision:
        _raise_revision_conflict(
            body.expected_revision, job.revision, "return for edits"
        )

    now = utcnow_naive()
    expected_revision = body.expected_revision
    res = db.execute(
        update(JobRequisition)
        .where(
            JobRequisition.id == job.id,
            JobRequisition.organization_id == org.id,
            JobRequisition.status == JobRequisitionStatus.PENDING_APPROVAL.value,
            JobRequisition.revision == expected_revision,
        )
        .values(
            status=JobRequisitionStatus.CHANGES_REQUESTED.value,
            revision=JobRequisition.revision + 1,
            reviewed_by_user_id=actor.user_id,
            reviewed_at=now,
            review_notes=body.note,
            updated_by_user_id=actor.user_id,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("return for edits")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.changes_requested",
        "job_requisition",
        str(job.id),
        {
            "from_status": JobRequisitionStatus.PENDING_APPROVAL.value,
            "to_status": JobRequisitionStatus.CHANGES_REQUESTED.value,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
            "title": job.title,
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.post(
    "/{org_id}/jobs/{job_id}/publish", response_model=JobRequisitionResponse
)
def publish_job_requisition(
    org_id: str,
    job_id: str,
    body: JobTransitionRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db,
        org_id,
        current_user_id,
        allowed_roles=ADMIN_ROLES,
        lock_org=True,
    )
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status != JobRequisitionStatus.APPROVED.value:
        _raise_status_conflict("Only approved requisitions can be published", job)
    if job.revision != body.expected_revision:
        _raise_revision_conflict(body.expected_revision, job.revision, "publish")

    now = utcnow_naive()
    expected_revision = body.expected_revision
    published_slug = ""
    res = None
    for attempt in range(5):
        candidate_slug = _slugify_job(job.title)
        try:
            with db.begin_nested():
                res = db.execute(
                    update(JobRequisition)
                    .where(
                        JobRequisition.id == job.id,
                        JobRequisition.organization_id == org.id,
                        JobRequisition.status == JobRequisitionStatus.APPROVED.value,
                        JobRequisition.revision == expected_revision,
                    )
                    .values(
                        slug=candidate_slug,
                        status=JobRequisitionStatus.PUBLISHED.value,
                        revision=JobRequisition.revision + 1,
                        published_by_user_id=actor.user_id,
                        published_at=now,
                        updated_by_user_id=actor.user_id,
                        updated_at=now,
                    )
                )
            published_slug = candidate_slug
            break
        except IntegrityError:
            if attempt == 4:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Unable to allocate a unique public URL slug for this job. Please try publishing again.",
                )

    if res is None or res.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("publish")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.published",
        "job_requisition",
        str(job.id),
        {
            "from_status": JobRequisitionStatus.APPROVED.value,
            "to_status": JobRequisitionStatus.PUBLISHED.value,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
            "title": job.title,
            "slug": published_slug,
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


@org_jobs_router.post(
    "/{org_id}/jobs/{job_id}/close", response_model=JobRequisitionResponse
)
def close_job_requisition(
    org_id: str,
    job_id: str,
    body: JobReviewNoteRequest,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    org, actor = _get_org_and_membership(
        db,
        org_id,
        current_user_id,
        allowed_roles=ADMIN_ROLES,
        lock_org=True,
    )
    job = _get_job_for_org(db, org.id, job_id, populate=True)
    if job.status not in CLOSEABLE_STATUSES:
        _raise_status_conflict(
            "Only approved or published requisitions can be closed", job
        )
    if job.revision != body.expected_revision:
        _raise_revision_conflict(body.expected_revision, job.revision, "close")

    now = utcnow_naive()
    prev_status = job.status
    expected_revision = body.expected_revision
    note = body.note
    update_values = {
        "status": JobRequisitionStatus.CLOSED.value,
        "revision": JobRequisition.revision + 1,
        "closed_by_user_id": actor.user_id,
        "closed_at": now,
        "updated_by_user_id": actor.user_id,
        "updated_at": now,
    }
    if note:
        update_values["review_notes"] = note

    res = db.execute(
        update(JobRequisition)
        .where(
            JobRequisition.id == job.id,
            JobRequisition.organization_id == org.id,
            JobRequisition.status.in_(CLOSEABLE_STATUSES),
            JobRequisition.revision == expected_revision,
        )
        .values(**update_values)
    )
    if res.rowcount != 1:
        db.rollback()
        _raise_stale_update_conflict("close")

    _record_audit(
        db,
        org.id,
        actor.user_id,
        "job_requisition.closed",
        "job_requisition",
        str(job.id),
        {
            "from_status": prev_status,
            "to_status": JobRequisitionStatus.CLOSED.value,
            "from_revision": expected_revision,
            "to_revision": expected_revision + 1,
            "title": job.title,
            "has_note": bool(note),
        },
    )
    db.commit()
    db.refresh(job)
    return _serialize_job_single(db, job, org.slug)


# ---------------------------------------------------------------------------
# Public Read-Only Careers Board Endpoints (No Authentication Required)
# ---------------------------------------------------------------------------


@careers_router.get("/{org_slug}", response_model=PublicCareersBoardResponse)
def get_public_careers_board(
    org_slug: str,
    q: Optional[str] = Query(default=None, max_length=120),
    department: Optional[str] = Query(default=None, max_length=100),
    location: Optional[str] = Query(default=None, max_length=160),
    employment_type: Optional[EmploymentTypeLiteral] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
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
            status_code=status.HTTP_404_NOT_FOUND, detail="Careers page not found"
        )

    base_q = db.query(JobRequisition).filter(
        JobRequisition.organization_id == org.id,
        JobRequisition.status == JobRequisitionStatus.PUBLISHED.value,
    )

    departments = [
        row[0]
        for row in (
            db.query(func.distinct(JobRequisition.department))
            .filter(
                JobRequisition.organization_id == org.id,
                JobRequisition.status == JobRequisitionStatus.PUBLISHED.value,
                JobRequisition.department.isnot(None),
                JobRequisition.department != "",
            )
            .order_by(JobRequisition.department.asc())
            .all()
        )
        if row[0]
    ]
    locations = [
        row[0]
        for row in (
            db.query(func.distinct(JobRequisition.location))
            .filter(
                JobRequisition.organization_id == org.id,
                JobRequisition.status == JobRequisitionStatus.PUBLISHED.value,
                JobRequisition.location != "",
            )
            .order_by(JobRequisition.location.asc())
            .all()
        )
        if row[0]
    ]

    filtered = base_q
    if department and department.strip():
        filtered = filtered.filter(
            func.lower(JobRequisition.department) == department.strip().lower()
        )
    if location and location.strip():
        filtered = filtered.filter(
            func.lower(JobRequisition.location) == location.strip().lower()
        )
    if employment_type:
        filtered = filtered.filter(JobRequisition.employment_type == employment_type)
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip().lower())}%"
        filtered = filtered.filter(
            or_(
                func.lower(JobRequisition.title).like(pattern, escape="\\"),
                func.lower(JobRequisition.location).like(pattern, escape="\\"),
                func.lower(func.coalesce(JobRequisition.department, "")).like(
                    pattern, escape="\\"
                ),
            )
        )

    total = int(filtered.count())
    jobs = (
        filtered.order_by(
            JobRequisition.published_at.desc(),
            JobRequisition.created_at.desc(),
            JobRequisition.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )

    return PublicCareersBoardResponse(
        organization=_serialize_public_org(org),
        jobs=[_serialize_public_job(job) for job in jobs],
        total=total,
        departments=departments,
        locations=locations,
        applications_enabled=not access.internal_only(),
    )


@careers_router.get(
    "/{org_slug}/jobs/{job_ref}", response_model=PublicJobDetailResponse
)
def get_public_job_detail(
    org_slug: str,
    job_ref: str,
    db: Session = Depends(get_db),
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

    raw_ref = job_ref.strip()
    job: Optional[JobRequisition] = None
    try:
        ref_uuid = uuid.UUID(raw_ref)
    except (ValueError, TypeError):
        ref_uuid = None

    if ref_uuid is not None:
        job = (
            db.query(JobRequisition)
            .filter(
                JobRequisition.organization_id == org.id,
                JobRequisition.id == ref_uuid,
                JobRequisition.status == JobRequisitionStatus.PUBLISHED.value,
            )
            .first()
        )
    elif SLUG_RE.match(raw_ref.lower()):
        job = (
            db.query(JobRequisition)
            .filter(
                JobRequisition.organization_id == org.id,
                JobRequisition.slug == raw_ref.lower(),
                JobRequisition.status == JobRequisitionStatus.PUBLISHED.value,
            )
            .first()
        )

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found"
        )

    return PublicJobDetailResponse(
        organization=_serialize_public_org(org),
        job=_serialize_public_job(job),
        applications_enabled=not access.internal_only(),
    )
