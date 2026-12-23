"""Tenant-scoped leave requests. All mutations serialize on the organization."""

import hmac
import json
from datetime import datetime, time
from typing import Literal
from uuid import UUID, uuid4

from app.models.helpdesk import PolicyArticle
from app.models.leave import LeavePolicy, LeaveRequest
from app.models.meeting import Meeting, MeetingParticipant
from app.models.organization import Employee, Organization, utcnow_naive
from app.models.shift import Shift
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import ADMIN_ROLES, STAFF_ROLES, _record_audit
from app.services.leave import (
    Dates,
    PolicyInput,
    Preview,
    Submission,
    business_days,
    extract_allowance,
    parse_prompt,
)
from config import settings
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func

router = APIRouter(prefix="/api/v1/organizations/{org_id}/leave", tags=["Leave"])


def today():
    return utcnow_naive().date()


def _default_week(db, org):
    settings = db.get(Organization, org).operating_settings or {}
    return settings.get("working_days", list(range(5)))


def _policy(db, org, year):
    return db.get(LeavePolicy, (org, year))


def _rule(db, org, year, policy, through=None):
    # A reserved title gives each tenant exactly one source per year.
    articles = db.query(PolicyArticle).filter_by(
        organization_id=org, slug=f"paid leave {year}"
    )
    now = today()
    current = (
        articles.filter(
            PolicyArticle.effective_on.is_(None) | (PolicyArticle.effective_on <= now)
        )
        .order_by(PolicyArticle.version.desc())
        .first()
    )
    if not current:
        if not (policy and policy.source_version) and not articles.first():
            return None
        return {
            "error": "No effective allowance document. Ask HR to review publication dates."
        }
    end = max(now, through or now)
    if current.expires_on and current.expires_on <= end:
        return {
            "error": "The leave policy expires before or during this period. Ask HR for a current version."
        }
    if articles.filter(
        PolicyArticle.version > current.version, PolicyArticle.effective_on <= end
    ).first():
        return {
            "error": "A scheduled policy change affects these dates. Ask HR to review."
        }
    amount = extract_allowance(current.content)
    if amount is None:
        return {
            "error": "The allowance is ambiguous or conditional. HR must clarify the policy."
        }
    return {
        "title": current.title,
        "version": current.version,
        "allowance": amount,
        "excerpt": current.content,
        "id": str(current.id),
        "active": bool(
            policy
            and policy.source_version == current.version
            and policy.allowance == amount
        ),
    }


def _require_rule(db, policy, end):
    if policy.source_version is None:
        return None
    rule = _rule(db, policy.organization_id, policy.year, policy, end)
    if rule and not rule.get("active"):
        raise HTTPException(
            409,
            rule.get("error", "The current allowance needs administrator approval."),
        )
    return rule


def _requests(db, org, year):
    return db.query(LeaveRequest).filter_by(organization_id=org, year=year)


def _balance(db, policy, uid):
    used = dict(
        _requests(db, policy.organization_id, policy.year)
        .filter_by(user_id=uid, kind="paid")
        .with_entities(LeaveRequest.status, func.sum(LeaveRequest.days))
        .group_by(LeaveRequest.status)
        .all()
    )
    return {
        "remaining": policy.allowance - used.get("approved", 0),
        "pending": used.get("pending", 0),
    }


def _item(row):
    return dict(
        id=row.id,
        kind=row.kind,
        start_date=row.start_date,
        end_date=row.end_date,
        days=row.days,
        status=row.status,
    )


def _save(db, member, action, target):
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "leave." + action,
        "leave_policy" if action == "policy" else "leave_request",
        str(target),
    )
    db.commit()
    return {"ok": True}


@router.get("")
def overview(year: int = Query(ge=2000, le=9998), ctx=Depends(employee_context)):
    db, m = ctx
    policy = _policy(db, m.organization_id, year)
    requests = _requests(db, m.organization_id, year)
    mine = (
        requests.filter_by(user_id=m.user_id)
        .order_by(LeaveRequest.created_at.desc())
        .all()
    )
    queue = []
    if m.role in STAFF_ROLES:
        pending = requests.filter(
            LeaveRequest.status == "pending", LeaveRequest.user_id != m.user_id
        )
        for row, name in (
            pending.join(
                Employee,
                (Employee.organization_id == LeaveRequest.organization_id)
                & (Employee.user_id == LeaveRequest.user_id),
            )
            .with_entities(LeaveRequest, Employee.full_name)
            .order_by(LeaveRequest.created_at)
            .all()
        ):
            queue.append({**_item(row), "name": name})
    return {
        "working_days": (
            (policy.working_days or list(range(5)))
            if policy
            else _default_week(db, m.organization_id)
        ),
        "rule": _rule(db, m.organization_id, year, policy),
        "today": today(),
        "mine": [_item(r) for r in mine],
        "queue": queue,
        "can_review": m.role in STAFF_ROLES,
        "can_configure": m.role in ADMIN_ROLES,
        "policy": (
            None
            if not policy
            else {
                "source_version": policy.source_version,
                "allowance": policy.allowance,
                "revision": policy.revision,
                "holidays": policy.holidays,
                "locked": requests.filter(
                    LeaveRequest.status.in_(["approved", "pending"])
                ).first()
                is not None,
                **_balance(db, policy, m.user_id),
            }
        ),
    }


@router.post("/policy")
def set_policy(body: PolicyInput, ctx=Depends(employee_write)):
    db, m = ctx
    if m.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only an owner or admin can set a policy.")
    if body.year not in (today().year, today().year + 1) or any(
        d.year != body.year for d in body.holidays
    ):
        raise HTTPException(
            422, "Use the current or next year and holidays within that year."
        )
    policy = _policy(db, m.organization_id, body.year)
    if (policy.revision if policy else 0) != body.expected_revision:
        raise HTTPException(409, "Policy changed. Refresh first.")
    rule = _rule(db, m.organization_id, body.year, policy)
    if not body.source_version and not (policy and policy.source_version):
        rule = None
    if rule and rule.get("error"):
        raise HTTPException(409, rule["error"])
    if rule and (
        body.source_version != rule["version"] or body.allowance != rule["allowance"]
    ):
        raise HTTPException(
            409, "Review the latest published allowance and confirm its exact value."
        )
    if not rule and body.source_version is not None:
        raise HTTPException(409, "The source is no longer available.")
    holidays = sorted({d.isoformat() for d in body.holidays})
    committed = _requests(db, m.organization_id, body.year).filter(
        LeaveRequest.status.in_(["pending", "approved"])
    )
    if committed.first():
        if not rule or rule["active"] or policy.holidays != holidays:
            raise HTTPException(
                409, "Existing requests lock manual changes and the holiday calendar."
            )
        over_limit = (
            committed.filter(LeaveRequest.kind == "paid")
            .with_entities(LeaveRequest.user_id)
            .group_by(LeaveRequest.user_id)
            .having(func.sum(LeaveRequest.days) > body.allowance)
            .first()
        )
        if over_limit:
            raise HTTPException(
                409, "This allowance cannot cover existing paid requests. Refer to HR."
            )
    if not policy:
        week = _default_week(db, m.organization_id)
        if (
            body.expected_working_days is not None
            and body.expected_working_days != week
        ):
            raise HTTPException(
                409, "Working days changed. Refresh the calendar and review again."
            )
        policy = LeavePolicy(
            organization_id=m.organization_id, year=body.year, working_days=week
        )
        db.add(policy)
    policy.allowance = body.allowance
    policy.revision = body.expected_revision + 1
    policy.holidays = holidays
    policy.source_version = body.source_version
    if rule:
        _record_audit(
            db,
            m.organization_id,
            m.user_id,
            "leave.rule_approved",
            "policy_articles",
            rule["id"],
            {
                "year": body.year,
                "version": body.source_version,
                "revision": policy.revision,
                "allowance": policy.allowance,
            },
        )
    return _save(db, m, "policy", body.year)


def _plan(db, m, dates, request_id):
    start, end = dates.start_date, dates.end_date
    if start < today() or end < start or start.year != end.year:
        raise HTTPException(
            422, "Choose dates from today onward within one calendar year."
        )
    policy = _policy(db, m.organization_id, start.year)
    if not policy:
        raise HTTPException(
            409, f"Ask an owner or admin to configure leave for {start.year}."
        )
    source = _require_rule(db, policy, end)
    days = business_days(start, end, policy.holidays, policy.working_days or range(5))
    if not days:
        raise HTTPException(422, "These dates contain no working days.")
    if (
        _requests(db, m.organization_id, start.year)
        .filter(
            LeaveRequest.user_id == m.user_id,
            LeaveRequest.status.in_(["pending", "approved"]),
            LeaveRequest.start_date <= end,
            LeaveRequest.end_date >= start,
        )
        .first()
    ):
        raise HTTPException(409, "These dates overlap a pending or approved request.")
    balance = _balance(db, policy, m.user_id)
    if dates.kind == "paid" and days > balance["remaining"] - balance["pending"]:
        raise HTTPException(409, "Insufficient paid days after pending requests.")
    plan = dict(
        request_id=request_id,
        kind=dates.kind,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        days=days,
        revision=policy.revision,
        **balance,
    )
    if source:
        plan["source"] = source
    payload = json.dumps(
        ["leave-v1", str(m.organization_id), str(m.user_id), plan], sort_keys=True
    )
    plan["token"] = hmac.new(
        settings.JWT_SECRET_KEY.encode(), payload.encode(), "sha256"
    ).hexdigest()
    return plan


@router.post("/preview")
def preview(body: Preview | Dates, ctx=Depends(employee_context)):
    try:
        dates = (
            parse_prompt(body.prompt, today()) if isinstance(body, Preview) else body
        )
    except ValueError as exc:
        raise HTTPException(
            422, "Check the dates. Try ‘leave next Monday and Tuesday’."
        ) from exc
    return _plan(*ctx, dates, uuid4().hex)


@router.post("/requests")
def submit(body: Submission, ctx=Depends(employee_write)):
    db, m = ctx
    key = UUID(body.request_id)
    prior = db.get(LeaveRequest, key)
    if prior:
        if (
            prior.organization_id,
            prior.user_id,
            prior.kind,
            prior.start_date,
            prior.end_date,
        ) == (m.organization_id, m.user_id, body.kind, body.start_date, body.end_date):
            return _item(prior)
        raise HTTPException(409, "Preview this request again.")
    plan = _plan(db, m, body, body.request_id)
    if not hmac.compare_digest(plan["token"], body.token):
        raise HTTPException(
            409, "The preview changed. Review the new dates and balance first."
        )
    row = LeaveRequest(
        id=key,
        organization_id=m.organization_id,
        year=body.start_date.year,
        user_id=m.user_id,
        kind=body.kind,
        start_date=body.start_date,
        end_date=body.end_date,
        days=plan["days"],
        status="pending",
    )
    db.add(row)
    result = _item(row)
    _save(db, m, "submitted", key)
    return result


@router.post("/requests/{request_id}/{action}")
def decide(
    request_id: UUID,
    action: Literal["approve", "reject", "cancel"],
    ctx=Depends(employee_write),
):
    db, m = ctx
    row = (
        db.query(LeaveRequest)
        .filter_by(id=request_id, organization_id=m.organization_id)
        .first()
    )
    if not row or (row.user_id != m.user_id and m.role not in STAFF_ROLES):
        raise HTTPException(404, "Request not found.")
    if action == "cancel":
        if row.user_id != m.user_id:
            raise HTTPException(403, "Only the requester can cancel.")
        if row.status != "pending" and not (
            row.status == "approved" and row.start_date > today()
        ):
            raise HTTPException(409, "This request can no longer be cancelled.")
        row.status = "cancelled"
    else:
        if m.role not in STAFF_ROLES or row.user_id == m.user_id:
            raise HTTPException(
                403, "A different staff member must review this request."
            )
        if row.status != "pending":
            raise HTTPException(409, "This request was already processed.")
        if action == "approve":
            employee = active_employee(db, m.organization_id, row.user_id)
            if (
                db.query(Shift.id)
                .filter(
                    Shift.organization_id == m.organization_id,
                    Shift.employee_id == employee.id,
                    Shift.cancelled_at.is_(None),
                    Shift.starts_at <= datetime.combine(row.end_date, time.max),
                    Shift.ends_at > datetime.combine(row.start_date, time.min),
                )
                .first()
            ):
                raise HTTPException(
                    409,
                    "Reschedule or cancel overlapping shifts before approving leave.",
                )
            if (
                db.query(Meeting.id)
                .join(
                    MeetingParticipant,
                    (MeetingParticipant.organization_id == Meeting.organization_id)
                    & (MeetingParticipant.meeting_id == Meeting.id),
                )
                .filter(
                    Meeting.organization_id == m.organization_id,
                    MeetingParticipant.employee_id == employee.id,
                    Meeting.cancelled_at.is_(None),
                    Meeting.starts_at <= datetime.combine(row.end_date, time.max),
                    Meeting.ends_at > datetime.combine(row.start_date, time.min),
                )
                .first()
            ):
                raise HTTPException(
                    409,
                    "Reschedule or cancel overlapping meetings before approving leave.",
                )
            if row.start_date < today():
                raise HTTPException(
                    409, "The start date has passed. Reject and request new dates."
                )
            policy = _policy(db, m.organization_id, row.year)
            _require_rule(db, policy, row.end_date)
            if (
                row.kind == "paid"
                and _balance(db, policy, row.user_id)["remaining"] < row.days
            ):
                raise HTTPException(409, "Insufficient balance.")
        row.status = "approved" if action == "approve" else "rejected"
    return _save(db, m, row.status, row.id)
