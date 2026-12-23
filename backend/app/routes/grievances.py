"""Confidential HR grievance intake, anonymous token tracking, triage workflow, and sanitized audit logs."""

import hashlib
import hmac
import secrets
from datetime import timezone
from typing import Literal
from uuid import UUID

from app.models.grievance import (
    GRIEVANCE_CATEGORIES,
    GRIEVANCE_SEVERITIES,
    Grievance,
    GrievanceMessage,
)
from app.models.organization import OrganizationMembership, utcnow_naive
from app.models.user import User
from app.routes.employee_context import employee_context, employee_write
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/grievances", tags=["Grievances"]
)

Category = Literal[
    "harassment",
    "discrimination",
    "ethics",
    "workplace_safety",
    "compensation",
    "manager_conduct",
    "policy_violation",
    "other",
]
Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["submitted", "under_review", "resolved", "closed"]

_ALLOWED_TRANSITIONS = {
    "submitted": {"under_review", "resolved", "closed"},
    "under_review": {"resolved", "closed"},
    "resolved": {"under_review", "closed"},
    "closed": {"under_review"},
}


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _new_case_number() -> str:
    return "GRV-" + secrets.token_hex(4).upper()


class GrievanceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category
    severity: Severity = "medium"
    subject: str = Field(min_length=4, max_length=160)
    description: str = Field(min_length=10, max_length=6000)
    is_anonymous: bool = False

    @field_validator("subject", "description")
    @classmethod
    def _clean(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class GrievanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=1)
    status: Status | None = None
    severity: Severity | None = None
    assigned_hr_user_id: UUID | None = None
    internal_notes: str | None = Field(default=None, max_length=6000)
    resolution_note: str | None = Field(default=None, max_length=4000)


class MessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=2, max_length=4000)

    @field_validator("body")
    @classmethod
    def _clean(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Message is too short.")
        return cleaned


class TrackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_number: str = Field(min_length=6, max_length=20)
    tracking_token: str = Field(min_length=16, max_length=160)
    reply: str | None = Field(default=None, min_length=2, max_length=4000)


def _staff_write(ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required.")
    return db, member


def _user_names(db, user_ids: set) -> dict:
    clean_ids = [uid for uid in user_ids if uid is not None]
    if not clean_ids:
        return {}
    return {
        row.id: row.full_name
        for row in db.query(User.id, User.full_name)
        .filter(User.id.in_(clean_ids))
        .all()
    }


def _serialize(
    row: Grievance,
    names: dict,
    *,
    for_staff: bool,
    messages: list[GrievanceMessage] | None = None,
) -> dict:
    payload = {
        "id": row.id,
        "case_number": row.case_number,
        "category": row.category,
        "severity": row.severity,
        "status": row.status,
        "subject": row.subject,
        "description": row.description,
        "is_anonymous": row.is_anonymous,
        "reporter_name": (
            "Anonymous"
            if row.is_anonymous
            else names.get(row.reporter_user_id, "Former user")
        ),
        "resolution_note": row.resolution_note,
        "revision": row.revision,
        "created_at": row.created_at.replace(tzinfo=timezone.utc),
        "updated_at": row.updated_at.replace(tzinfo=timezone.utc),
        "resolved_at": (
            row.resolved_at.replace(tzinfo=timezone.utc) if row.resolved_at else None
        ),
    }
    if for_staff:
        payload["assigned_hr_user_id"] = row.assigned_hr_user_id
        payload["assigned_hr_name"] = (
            names.get(row.assigned_hr_user_id) if row.assigned_hr_user_id else None
        )
        payload["internal_notes"] = row.internal_notes
    if messages is not None:
        payload["messages"] = [
            {
                "id": msg.id,
                "sender_role": msg.sender_role,
                "body": msg.body,
                "created_at": msg.created_at.replace(tzinfo=timezone.utc),
            }
            for msg in messages
        ]
    return payload


def _audit(db, member, row: Grievance, action: str, *, anonymous_actor: bool = False):
    db.flush()
    # Strictly sanitized audit metadata: NO subject, description, notes, or reporter ID.
    _record_audit(
        db,
        member.organization_id,
        None if anonymous_actor else member.user_id,
        f"grievance.{action}",
        "grievance",
        row.case_number,
        {
            "category": row.category,
            "severity": row.severity,
            "status": row.status,
            "is_anonymous": row.is_anonymous,
            "revision": row.revision,
        },
    )


@router.get("")
def list_grievances(mine: bool = False, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    is_staff = member.role in STAFF_ROLES and not mine

    query = db.query(Grievance).filter(Grievance.organization_id == org)
    if is_staff:
        # Staff see org cases except never self-triaged (still visible as their own if mine=true).
        rows = query.order_by(Grievance.created_at.desc(), Grievance.id).all()
    else:
        rows = (
            query.filter(
                Grievance.is_anonymous.is_(False),
                Grievance.reporter_user_id == member.user_id,
            )
            .order_by(Grievance.created_at.desc(), Grievance.id)
            .all()
        )

    names = _user_names(
        db,
        {r.reporter_user_id for r in rows if not r.is_anonymous}
        | {r.assigned_hr_user_id for r in rows},
    )
    hr_options = []
    if is_staff:
        hr_rows = (
            db.query(User.id, User.full_name, OrganizationMembership.role)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .filter(
                OrganizationMembership.organization_id == org,
                OrganizationMembership.status == "active",
                OrganizationMembership.role.in_(STAFF_ROLES),
            )
            .order_by(User.full_name)
            .all()
        )
        hr_options = [
            {"id": u_id, "name": u_name, "role": u_role}
            for u_id, u_name, u_role in hr_rows
        ]

    return {
        "staff": is_staff,
        "categories": list(GRIEVANCE_CATEGORIES),
        "severities": list(GRIEVANCE_SEVERITIES),
        "hr_staff": hr_options,
        "items": [
            _serialize(
                r, names, for_staff=(is_staff and r.reporter_user_id != member.user_id)
            )
            for r in rows
        ],
    }


@router.post("", status_code=201)
def submit_grievance(body: GrievanceCreate, ctx=Depends(employee_write)):
    db, member = ctx
    org = member.organization_id
    tracking_token = secrets.token_urlsafe(24) if body.is_anonymous else None
    row = Grievance(
        organization_id=org,
        case_number=_new_case_number(),
        category=body.category,
        severity=body.severity,
        status="submitted",
        subject=body.subject,
        description=body.description,
        is_anonymous=body.is_anonymous,
        reporter_user_id=None if body.is_anonymous else member.user_id,
        tracking_token_hash=_hash_token(tracking_token) if tracking_token else None,
    )
    db.add(row)
    _audit(db, member, row, "submitted", anonymous_actor=body.is_anonymous)
    db.commit()
    db.refresh(row)

    names = _user_names(db, {row.reporter_user_id})
    out = _serialize(row, names, for_staff=False, messages=[])
    if tracking_token:
        out["tracking_token"] = tracking_token
    return out


@router.post("/track")
def track_anonymous_grievance(body: TrackRequest, ctx=Depends(employee_write)):
    db, member = ctx
    org = member.organization_id
    row = (
        db.query(Grievance)
        .filter_by(
            organization_id=org,
            case_number=body.case_number.strip().upper(),
            is_anonymous=True,
        )
        .first()
    )
    if not row or not row.tracking_token_hash:
        raise HTTPException(404, "Case not found or invalid tracking token.")
    if not hmac.compare_digest(
        row.tracking_token_hash, _hash_token(body.tracking_token.strip())
    ):
        raise HTTPException(404, "Case not found or invalid tracking token.")

    if body.reply and body.reply.strip():
        db.add(
            GrievanceMessage(
                organization_id=org,
                grievance_id=row.id,
                sender_role="reporter",
                sender_user_id=None,
                body=body.reply.strip(),
            )
        )
        row.updated_at = utcnow_naive()
        _audit(db, member, row, "reply", anonymous_actor=True)
        db.commit()

    msgs = (
        db.query(GrievanceMessage)
        .filter_by(organization_id=org, grievance_id=row.id)
        .order_by(GrievanceMessage.created_at, GrievanceMessage.id)
        .all()
    )
    return _serialize(row, {}, for_staff=False, messages=msgs)


@router.get("/{grievance_id}")
def get_grievance(grievance_id: UUID, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    row = db.query(Grievance).filter_by(organization_id=org, id=grievance_id).first()
    if not row:
        raise HTTPException(404, "Grievance case not found.")
    is_reporter = (not row.is_anonymous) and (row.reporter_user_id == member.user_id)
    is_staff = member.role in STAFF_ROLES
    if not is_reporter and not is_staff:
        raise HTTPException(404, "Grievance case not found.")

    msgs = (
        db.query(GrievanceMessage)
        .filter_by(organization_id=org, grievance_id=row.id)
        .order_by(GrievanceMessage.created_at, GrievanceMessage.id)
        .all()
    )
    names = _user_names(db, {row.reporter_user_id, row.assigned_hr_user_id})
    return _serialize(
        row, names, for_staff=(is_staff and not is_reporter), messages=msgs
    )


@router.patch("/{grievance_id}")
def update_grievance(
    grievance_id: UUID, body: GrievanceUpdate, ctx=Depends(_staff_write)
):
    db, member = ctx
    org = member.organization_id
    row = db.query(Grievance).filter_by(organization_id=org, id=grievance_id).first()
    if not row:
        raise HTTPException(404, "Grievance case not found.")
    if (not row.is_anonymous) and (row.reporter_user_id == member.user_id):
        raise HTTPException(
            403, "You cannot triage or resolve a grievance you reported."
        )
    if row.revision != body.expected_revision:
        raise HTTPException(
            409, "Case was updated by someone else. Refresh before retrying."
        )

    if body.status is not None and body.status != row.status:
        if body.status not in _ALLOWED_TRANSITIONS[row.status]:
            raise HTTPException(
                422, f"Cannot transition grievance from {row.status} to {body.status}."
            )
        row.status = body.status
        row.resolved_at = (
            utcnow_naive() if body.status in ("resolved", "closed") else None
        )

    if body.severity is not None:
        row.severity = body.severity
    if "assigned_hr_user_id" in body.model_fields_set:
        if body.assigned_hr_user_id is not None:
            valid = (
                db.query(OrganizationMembership)
                .filter(
                    OrganizationMembership.organization_id == org,
                    OrganizationMembership.user_id == body.assigned_hr_user_id,
                    OrganizationMembership.status == "active",
                    OrganizationMembership.role.in_(STAFF_ROLES),
                )
                .first()
            )
            if not valid:
                raise HTTPException(404, "Assigned HR staff member not found.")
        row.assigned_hr_user_id = body.assigned_hr_user_id
    if "internal_notes" in body.model_fields_set:
        row.internal_notes = (
            body.internal_notes.strip()
            if body.internal_notes and body.internal_notes.strip()
            else None
        )
    if "resolution_note" in body.model_fields_set:
        row.resolution_note = (
            body.resolution_note.strip()
            if body.resolution_note and body.resolution_note.strip()
            else None
        )

    row.revision += 1
    row.updated_at = utcnow_naive()
    _audit(db, member, row, "updated")
    db.commit()

    msgs = (
        db.query(GrievanceMessage)
        .filter_by(organization_id=org, grievance_id=row.id)
        .order_by(GrievanceMessage.created_at, GrievanceMessage.id)
        .all()
    )
    names = _user_names(db, {row.reporter_user_id, row.assigned_hr_user_id})
    return _serialize(row, names, for_staff=True, messages=msgs)


@router.post("/{grievance_id}/messages", status_code=201)
def post_grievance_message(
    grievance_id: UUID, body: MessageBody, ctx=Depends(employee_write)
):
    db, member = ctx
    org = member.organization_id
    row = db.query(Grievance).filter_by(organization_id=org, id=grievance_id).first()
    if not row:
        raise HTTPException(404, "Grievance case not found.")
    is_reporter = (not row.is_anonymous) and (row.reporter_user_id == member.user_id)
    is_staff = member.role in STAFF_ROLES
    if not is_reporter and not is_staff:
        raise HTTPException(404, "Grievance case not found.")

    role = "reporter" if is_reporter else "hr"
    msg = GrievanceMessage(
        organization_id=org,
        grievance_id=row.id,
        sender_role=role,
        sender_user_id=member.user_id,
        body=body.body,
    )
    db.add(msg)
    row.updated_at = utcnow_naive()
    _audit(db, member, row, "reply")
    db.commit()
    db.refresh(msg)
    return {
        "id": msg.id,
        "sender_role": msg.sender_role,
        "body": msg.body,
        "created_at": msg.created_at.replace(tzinfo=timezone.utc),
    }
