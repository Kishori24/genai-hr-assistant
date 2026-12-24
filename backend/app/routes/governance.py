"""Phase 5 Enterprise Controls: Governance posture, redacted audit export (CSV/JSON), and retention policies."""

import csv
import io
import json
from datetime import timedelta, timezone
from typing import Literal
from uuid import UUID

from app.models.governance import RetentionPolicy
from app.models.grievance import Grievance
from app.models.meeting import (
    PRIVATE_MEETING_TYPES,
    Meeting,
    MeetingParticipant,
    MeetingTranscript,
)
from app.models.onboarding import OnboardingPlan
from app.models.organization import (
    AuditLog,
    Employee,
    Organization,
    OrganizationMembership,
    utcnow_naive,
)
from app.models.user import User
from app.models.vault import HrDocument
from app.routes.employee_context import employee_context, employee_write
from app.routes.organizations import ADMIN_ROLES, STAFF_ROLES, _record_audit
from app.routes.workspace import ChatLimiter
from app.services.llm_service import llm_service, provider_error
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/governance", tags=["Enterprise Governance"]
)


def _require_admin(member) -> None:
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Organization owner or admin access required.")


class AutomationControls(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    meeting_planning: bool
    transcript_processing: bool
    invite_planning: bool


def _controls(org):
    return (org.operating_settings or {}).get(
        "automation",
        {
            "revision": 0,
            "meeting_planning": False,
            "transcript_processing": False,
            "invite_planning": True,
        },
    )


@router.put("/automation")
def update_controls(body: AutomationControls, ctx=Depends(employee_write)):
    db, member = ctx
    _require_admin(member)
    org = db.get(Organization, member.organization_id)
    current = _controls(org)
    if body.revision != current["revision"]:
        raise HTTPException(409, "Controls changed. Refresh before saving.")
    saved = {**body.model_dump(), "revision": body.revision + 1}
    org.operating_settings = {**(org.operating_settings or {}), "automation": saved}
    _record_audit(
        db,
        org.id,
        member.user_id,
        "automation.configured",
        "organization",
        str(org.id),
        saved,
    )
    db.commit()
    return saved


_probe_limit = ChatLimiter(max_requests=3, window_seconds=60, max_concurrent=1)


@router.post("/provider-check")
async def provider_check(ctx=Depends(employee_context)):
    """Probe model metadata only. Never send tenant data or generate billable content."""
    db, member = ctx
    _require_admin(member)
    if not llm_service.is_configured():
        raise HTTPException(503, "No backend provider key is configured.")
    if llm_service.provider not in {"openai", "local", "groq"}:
        raise HTTPException(409, "This provider does not support the model check.")
    key = str(member.organization_id)
    db.close()
    _probe_limit.acquire(key)
    try:
        client = llm_service.openai_client.with_options(timeout=10, max_retries=0)
        if llm_service.provider == "local":
            catalog = await client.models.list()
            if not any(model.id == llm_service.model for model in catalog.data):
                raise HTTPException(503, "Local model unavailable.")
        else:
            await client.models.retrieve(llm_service.model)
        return {
            "checked_at": utcnow_naive().replace(tzinfo=timezone.utc),
            "model": llm_service.model,
            "metadata_access": True,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, provider_error(exc)) from None
    finally:
        _probe_limit.release(key)


def _csv_safe(value) -> str:
    """Neutralize spreadsheet formula injection when exporting CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _get_or_defaults(db, org_id: UUID) -> dict:
    pol = db.query(RetentionPolicy).filter_by(organization_id=org_id).first()
    if not pol:
        return {
            "configured": False,
            "audit_log_days": 365,
            "meeting_transcript_days": 180,
            "grievance_closed_days": 730,
            "onboarding_completed_days": 365,
            "updated_at": None,
        }
    return {
        "configured": True,
        "audit_log_days": pol.audit_log_days,
        "meeting_transcript_days": pol.meeting_transcript_days,
        "grievance_closed_days": pol.grievance_closed_days,
        "onboarding_completed_days": pol.onboarding_completed_days,
        "updated_at": pol.updated_at.replace(tzinfo=timezone.utc).isoformat(),
    }


def _preview_counts(db, org_id: UUID, policy: dict) -> dict:
    now = utcnow_naive()
    audit_cutoff = now - timedelta(days=policy["audit_log_days"])
    transcript_cutoff = now - timedelta(days=policy["meeting_transcript_days"])
    grievance_cutoff = now - timedelta(days=policy["grievance_closed_days"])
    onboarding_cutoff = now - timedelta(days=policy["onboarding_completed_days"])

    return {
        "audit_logs_eligible": db.query(AuditLog.id)
        .filter(AuditLog.organization_id == org_id, AuditLog.created_at < audit_cutoff)
        .count(),
        "meeting_transcripts_eligible": db.query(MeetingTranscript.id)
        .filter(
            MeetingTranscript.organization_id == org_id,
            MeetingTranscript.created_at < transcript_cutoff,
        )
        .count(),
        "closed_grievances_eligible": db.query(Grievance.id)
        .filter(
            Grievance.organization_id == org_id,
            Grievance.status.in_(("resolved", "closed")),
            Grievance.updated_at < grievance_cutoff,
        )
        .count(),
        "completed_onboarding_eligible": db.query(OnboardingPlan.id)
        .filter(
            OnboardingPlan.organization_id == org_id,
            OnboardingPlan.status == "completed",
            OnboardingPlan.updated_at < onboarding_cutoff,
        )
        .count(),
        "evaluated_at": now.replace(tzinfo=timezone.utc).isoformat(),
    }


class RetentionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audit_log_days: int = Field(ge=30, le=3650)
    meeting_transcript_days: int = Field(ge=7, le=3650)
    grievance_closed_days: int = Field(ge=30, le=3650)
    onboarding_completed_days: int = Field(ge=30, le=3650)


@router.get("/security-summary")
def security_summary(ctx=Depends(employee_context)):
    db, member = ctx
    _require_admin(member)
    org = member.organization_id
    policy = _get_or_defaults(db, org)
    return {
        "automation": _controls(db.get(Organization, org)),
        "provider": {
            "name": llm_service.provider,
            "model": llm_service.model,
            "configured": llm_service.is_configured(),
        },
        "members_active": db.query(OrganizationMembership.id)
        .filter_by(organization_id=org, status="active")
        .count(),
        "staff_active": db.query(OrganizationMembership.id)
        .filter(
            OrganizationMembership.organization_id == org,
            OrganizationMembership.status == "active",
            OrganizationMembership.role.in_(tuple(STAFF_ROLES)),
        )
        .count(),
        "employees_active": db.query(Employee.id)
        .filter_by(organization_id=org, status="active")
        .count(),
        "vault_documents": db.query(HrDocument.id)
        .filter_by(organization_id=org)
        .count(),
        "grievances_anonymous": db.query(Grievance.id)
        .filter_by(organization_id=org, is_anonymous=True)
        .count(),
        "audit_events_total": db.query(AuditLog.id)
        .filter_by(organization_id=org)
        .count(),
        "retention_configured": policy["configured"],
        "retention": policy,
    }


@router.get("/retention")
def get_retention(ctx=Depends(employee_context)):
    db, member = ctx
    _require_admin(member)
    org = member.organization_id
    policy = _get_or_defaults(db, org)
    return {"policy": policy, "preview": _preview_counts(db, org, policy)}


@router.put("/retention")
def update_retention(body: RetentionUpdate, ctx=Depends(employee_write)):
    db, member = ctx
    _require_admin(member)
    org = member.organization_id
    pol = db.query(RetentionPolicy).filter_by(organization_id=org).first()
    if not pol:
        pol = RetentionPolicy(organization_id=org)
        db.add(pol)
    pol.audit_log_days = body.audit_log_days
    pol.meeting_transcript_days = body.meeting_transcript_days
    pol.grievance_closed_days = body.grievance_closed_days
    pol.onboarding_completed_days = body.onboarding_completed_days
    pol.updated_by_user_id = member.user_id
    db.flush()
    _record_audit(
        db,
        org,
        member.user_id,
        "governance.retention_updated",
        "retention_policy",
        str(org),
        {
            "audit_log_days": pol.audit_log_days,
            "meeting_transcript_days": pol.meeting_transcript_days,
            "grievance_closed_days": pol.grievance_closed_days,
            "onboarding_completed_days": pol.onboarding_completed_days,
        },
    )
    db.commit()
    policy = _get_or_defaults(db, org)
    return {"policy": policy, "preview": _preview_counts(db, org, policy)}


@router.post("/retention/preview")
def preview_retention(ctx=Depends(employee_context)):
    db, member = ctx
    _require_admin(member)
    org = member.organization_id
    policy = _get_or_defaults(db, org)
    return {"policy": policy, "preview": _preview_counts(db, org, policy)}


@router.get("/audit-export")
def export_audit_logs(
    format: Literal["json", "csv"] = Query("csv"),
    action: str | None = Query(None, max_length=120),
    target_type: str | None = Query(None, max_length=80),
    limit: int = Query(500, ge=1, le=2000),
    ctx=Depends(employee_context),
):
    db, member = ctx
    _require_admin(member)
    org = member.organization_id

    q = (
        db.query(AuditLog, User.full_name)
        .outerjoin(
            User,
            and_(
                User.id == AuditLog.actor_user_id,
                AuditLog.action != "job_application.submitted",
            ),
        )
        .filter(AuditLog.organization_id == org)
    )
    if action and action.strip():
        q = q.filter(AuditLog.action.contains(action.strip()))
    if target_type and target_type.strip():
        q = q.filter(AuditLog.target_type == target_type.strip())
    rows = q.order_by(AuditLog.created_at.desc()).limit(limit).all()

    my_emp = (
        db.query(Employee.id)
        .filter_by(organization_id=org, user_id=member.user_id)
        .first()
    )
    my_emp_id = my_emp[0] if my_emp else None
    private_meeting_ids = {
        str(mid): (org_emp_id == my_emp_id)
        for mid, org_emp_id in db.query(
            Meeting.id, Meeting.organizer_employee_id
        ).filter(
            Meeting.organization_id == org,
            Meeting.meeting_type.in_(tuple(PRIVATE_MEETING_TYPES)),
        )
    }
    participating_private = set()
    if my_emp_id and private_meeting_ids:
        participating_private = {
            str(mid)
            for (mid,) in db.query(MeetingParticipant.meeting_id).filter(
                MeetingParticipant.organization_id == org,
                MeetingParticipant.employee_id == my_emp_id,
            )
        }

    records = []
    for entry, actor_name in rows:
        is_private_mtg = (
            entry.target_type in ("hr_meeting", "meeting")
            and entry.target_id in private_meeting_ids
        )
        hide_private = is_private_mtg and not (
            private_meeting_ids[entry.target_id]
            or entry.target_id in participating_private
        )
        if hide_private:
            records.append(
                {
                    "id": str(entry.id),
                    "created_at": entry.created_at.replace(
                        tzinfo=timezone.utc
                    ).isoformat(),
                    "action": "meeting.private_event",
                    "target_type": "hr_meeting",
                    "target_id": "",
                    "actor_name": "Restricted",
                    "metadata": {"restricted": True},
                }
            )
        else:
            records.append(
                {
                    "id": str(entry.id),
                    "created_at": entry.created_at.replace(
                        tzinfo=timezone.utc
                    ).isoformat(),
                    "action": entry.action,
                    "target_type": entry.target_type,
                    "target_id": entry.target_id or "",
                    "actor_name": actor_name
                    or ("Anonymous" if entry.actor_user_id is None else "Former user"),
                    "metadata": entry.metadata_json or {},
                }
            )

    _record_audit(
        db,
        org,
        member.user_id,
        "governance.audit_exported",
        "audit_log",
        None,
        {"format": format, "row_count": len(records)},
    )
    db.commit()

    headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if format == "json":
        headers["Content-Disposition"] = 'attachment; filename="veymant-audit-logs.json"'
        return Response(
            content=json.dumps({"items": records, "count": len(records)}, indent=2),
            media_type="application/json",
            headers=headers,
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "created_at",
            "action",
            "target_type",
            "target_id",
            "actor_name",
            "metadata_json",
        ]
    )
    for r in records:
        writer.writerow(
            [
                _csv_safe(r["id"]),
                _csv_safe(r["created_at"]),
                _csv_safe(r["action"]),
                _csv_safe(r["target_type"]),
                _csv_safe(r["target_id"]),
                _csv_safe(r["actor_name"]),
                _csv_safe(json.dumps(r["metadata"], sort_keys=True)),
            ]
        )
    headers["Content-Disposition"] = 'attachment; filename="veymant-audit-logs.csv"'
    return Response(
        content=buf.getvalue(), media_type="text/csv; charset=utf-8", headers=headers
    )
