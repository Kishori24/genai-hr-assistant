"""Role-scoped inbox derived from current records. No message contents are returned."""

from datetime import timezone

from app.models.attendance import TimeEntry
from app.models.grievance import Grievance
from app.models.helpdesk import HelpRequest
from app.models.leave import LeaveRequest
from app.models.meeting import MeetingReminder
from app.models.org_ops import Announcement, AnnouncementRead
from app.models.organization import utcnow_naive
from app.routes.employee_context import active_employee, employee_context
from app.routes.organizations import STAFF_ROLES
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/api/v1/organizations/{org_id}", tags=["Employee inbox"])


@router.get("/activity")
def activity(ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    uid = member.user_id
    inbox = []
    recent = []
    emp = active_employee(db, org, uid)
    from app.models.meeting import Meeting

    now = utcnow_naive()
    due_reminders = (
        db.query(MeetingReminder)
        .join(
            Meeting,
            (Meeting.organization_id == MeetingReminder.organization_id)
            & (Meeting.id == MeetingReminder.meeting_id),
        )
        .filter(
            MeetingReminder.organization_id == org,
            MeetingReminder.recipient_employee_id == emp.id,
            MeetingReminder.status == "scheduled",
            MeetingReminder.remind_at <= now,
            Meeting.cancelled_at.is_(None),
            Meeting.ends_at >= now,
        )
        .count()
    )
    if due_reminders:
        label = (
            "1 reminder due" if due_reminders == 1 else f"{due_reminders} reminders due"
        )
        inbox.append({"page": "Meetings", "text": f"Meetings · {label}"})
    all_anns = db.query(Announcement).filter_by(organization_id=org).all()
    read_ids = {
        r.announcement_id
        for r in db.query(AnnouncementRead.announcement_id).filter_by(
            organization_id=org, user_id=uid
        )
    }
    unread_anns = sum(
        1
        for a in all_anns
        if a.id not in read_ids
        and (
            member.role in STAFF_ROLES
            or (
                a.audience != "staff"
                and (
                    not a.department
                    or (emp.department or "").strip().lower()
                    == a.department.strip().lower()
                )
            )
        )
    )
    if unread_anns:
        inbox.append(
            {"page": "Announcements", "text": f"Announcements · {unread_anns} unread"}
        )
    if member.role in STAFF_ROLES:
        open_cases = (
            db.query(Grievance)
            .filter(
                Grievance.organization_id == org,
                Grievance.status.in_(("submitted", "under_review")),
                (Grievance.reporter_user_id.is_(None))
                | (Grievance.reporter_user_id != uid),
            )
            .count()
        )
        if open_cases:
            inbox.append(
                {
                    "page": "Grievances",
                    "text": f"Grievances · {open_cases} open case(s)",
                }
            )
    for model, page, label, outcomes in (
        (LeaveRequest, "Leave", "Leave", ("approved", "rejected")),
        (TimeEntry, "Attendance", "Timesheet", ("approved", "returned")),
        (HelpRequest, "HR Helpdesk", "HR question", ()),
    ):
        tickets = model is HelpRequest
        records = db.query(model).filter_by(organization_id=org)
        if member.role in STAFF_ROLES:
            pending = model.answer.is_(None) if tickets else model.status == "pending"
            count = records.filter(model.user_id != uid, pending).count()
            if count:
                inbox.append(
                    {"page": page, "text": f"{page} · {count} awaiting review"}
                )
        stamp = model.answered_at if tickets else model.updated_at
        resolved = stamp.is_not(None) if tickets else model.status.in_(outcomes)
        for row in (
            records.filter(model.user_id == uid, resolved)
            .order_by(stamp.desc())
            .limit(5)
        ):
            time = row.answered_at if tickets else row.updated_at
            status = "answered" if tickets else row.status
            recent.append(
                {
                    "page": page,
                    "text": f"{label} {status}",
                    "at": time.replace(tzinfo=timezone.utc),
                }
            )
    return {
        "inbox": inbox,
        "recent": sorted(recent, key=lambda item: item["at"], reverse=True)[:5],
    }


@router.get("/operations/brief")
def operations_brief(ctx=Depends(employee_context)):
    """Live, role-filtered counts. Never forward the result to a model."""
    from datetime import timedelta

    from app.models.helpdesk import PolicyProposal
    from app.models.job_interview import JobInterview
    from app.models.job_requisition import JobRequisition
    from app.models.meeting import Meeting, MeetingParticipant
    from app.models.onboarding import OnboardingPlan, OnboardingTask
    from app.models.organization import AIActionPlan
    from app.routes.organizations import ADMIN_ROLES

    db, member = ctx
    org, uid = member.organization_id, member.user_id
    employee = active_employee(db, org, uid)
    now = utcnow_naive()
    until = now + timedelta(hours=24)
    items = []

    def add(page, label, count):
        items.append({"page": page, "label": label, "count": count})

    from app.models.assignment import Assignment

    assignments = db.query(Assignment).filter_by(organization_id=org)
    add(
        "Assignments",
        "My outstanding assignments",
        assignments.filter(
            Assignment.recipient_id == uid,
            Assignment.employee_id == employee.id,
            Assignment.status.in_(["assigned", "returned"]),
        ).count(),
    )
    if member.role in STAFF_ROLES:
        add(
            "Assignments",
            "Employee submissions awaiting review",
            assignments.filter(
                Assignment.recipient_id != uid, Assignment.status == "submitted"
            ).count(),
        )

    if member.role in ADMIN_ROLES:
        from app.models.payroll import PayStatement

        add(
            "Payroll",
            "Statements awaiting independent review",
            db.query(PayStatement)
            .filter_by(organization_id=org, status="review")
            .filter(PayStatement.author_id != uid, PayStatement.recipient_id != uid)
            .count(),
        )
        add(
            "HR Helpdesk",
            "Policy drafts awaiting independent review",
            db.query(PolicyProposal)
            .filter_by(organization_id=org)
            .filter(PolicyProposal.author_id != uid)
            .count(),
        )
        add(
            "Recruitment",
            "Requisitions awaiting approval",
            db.query(JobRequisition)
            .filter_by(organization_id=org, status="pending_approval")
            .count(),
        )
    if member.role in STAFF_ROLES:
        for model, page, label in (
            (LeaveRequest, "Leave", "Leave requests awaiting review"),
            (TimeEntry, "Attendance", "Timesheets awaiting review"),
            (HelpRequest, "HR Helpdesk", "Unanswered employee questions"),
        ):
            condition = (
                model.answer.is_(None)
                if model is HelpRequest
                else model.status == "pending"
            )
            add(
                page,
                label,
                db.query(model)
                .filter_by(organization_id=org)
                .filter(model.user_id != uid, condition)
                .count(),
            )
        add(
            "Organization",
            "Your actions awaiting confirmation",
            db.query(AIActionPlan)
            .filter_by(
                organization_id=org, actor_user_id=uid, status="pending_confirmation"
            )
            .count(),
        )
        add(
            "Recruitment",
            "Scheduled interviews in the next 24 hours",
            db.query(JobInterview)
            .filter_by(organization_id=org, status="scheduled")
            .filter(JobInterview.starts_at >= now, JobInterview.starts_at < until)
            .count(),
        )
    tasks = (
        db.query(OnboardingTask)
        .join(
            OnboardingPlan,
            (OnboardingTask.organization_id == OnboardingPlan.organization_id)
            & (OnboardingTask.plan_id == OnboardingPlan.id),
        )
        .filter(
            OnboardingPlan.organization_id == org,
            OnboardingPlan.status == "active",
            OnboardingTask.status != "completed",
            OnboardingTask.due_date <= now.date(),
        )
    )
    if member.role not in STAFF_ROLES:
        tasks = tasks.filter(
            OnboardingPlan.employee_id == employee.id,
            OnboardingTask.owner_role == "employee",
        )
    add("Onboarding", "Onboarding tasks due or overdue (UTC)", tasks.count())
    add(
        "Meetings",
        "Your meetings in the next 24 hours",
        db.query(Meeting)
        .join(
            MeetingParticipant,
            (Meeting.organization_id == MeetingParticipant.organization_id)
            & (Meeting.id == MeetingParticipant.meeting_id),
        )
        .filter(
            Meeting.organization_id == org,
            MeetingParticipant.employee_id == employee.id,
            Meeting.cancelled_at.is_(None),
            Meeting.starts_at >= now,
            Meeting.starts_at < until,
        )
        .count(),
    )
    return {
        "checked_at": now.replace(tzinfo=timezone.utc),
        "items": sorted(items, key=lambda item: not item["count"]),
    }
