"""Policy extracts and employee-initiated HR requests. No external model calls."""

import re
from datetime import date, timezone
from typing import Literal
from uuid import UUID

from app.models.helpdesk import HelpRequest, PolicyArticle, PolicyProposal
from app.models.organization import (
    Employee,
    Organization,
    OrganizationMembership,
    utcnow_naive,
)
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func

router = APIRouter(prefix="/api/v1/organizations/{org_id}/helpdesk", tags=["Helpdesk"])


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Publish(Input):
    effective_on: date | None = None
    expires_on: date | None = None
    title: str = Field(min_length=2, max_length=120, pattern=r"^[^\x00\r\n]+$")
    content: str = Field(min_length=1, max_length=16000, pattern=r"^[^\x00]+$")
    expected_version: int = Field(strict=True, ge=0)


class Message(Input):
    text: str = Field(min_length=2, max_length=2000, pattern=r"^[^\x00]+$")


def _staff(member):
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access required.")


def _articles(db, org_id):
    today = utcnow_naive().date()
    versions = (
        db.query(PolicyArticle.slug, func.max(PolicyArticle.version).label("latest"))
        .filter_by(organization_id=org_id)
        .filter(
            (PolicyArticle.effective_on.is_(None))
            | (PolicyArticle.effective_on <= today)
        )
        .group_by(PolicyArticle.slug)
        .subquery()
    )
    return (
        db.query(PolicyArticle)
        .join(
            versions,
            (PolicyArticle.slug == versions.c.slug)
            & (PolicyArticle.version == versions.c.latest),
        )
        .filter(
            PolicyArticle.organization_id == org_id,
            PolicyArticle.expires_on.is_(None) | (PolicyArticle.expires_on > today),
        )
    )


def _save(db, m, record, action, metadata=None):
    db.flush()
    _record_audit(
        db,
        m.organization_id,
        m.user_id,
        action,
        record.__tablename__,
        str(record.id),
        metadata,
    )
    result = {"id": record.id}
    db.commit()
    return result


@router.post("/articles", status_code=201)
def publish(body: Publish, ctx=Depends(employee_write)):
    db, m = ctx
    _staff(m)
    if db.get(Organization, m.organization_id).policy_review_required:
        raise HTTPException(409, "Submit this policy for independent review.")
    return _publish(db, m, body)


def _validate(db, m, body):
    if body.expires_on and body.expires_on <= max(
        utcnow_naive().date(), body.effective_on or date.min
    ):
        raise HTTPException(422, "Expiry must follow today and the effective date.")
    slug = " ".join(body.title.casefold().split())
    if len(slug) > 160:
        raise HTTPException(422, "Use a shorter title.")
    latest = (
        db.query(func.max(PolicyArticle.version))
        .filter_by(organization_id=m.organization_id, slug=slug)
        .scalar()
    )
    if body.expected_version != (latest or 0):
        raise HTTPException(
            409,
            "Policy already exists or changed. Refresh and select the latest version.",
        )
    return slug


def _publish(db, m, body, proposal_id=None):
    slug = _validate(db, m, body)
    article = PolicyArticle(
        effective_on=body.effective_on or utcnow_naive().date(),
        expires_on=body.expires_on,
        organization_id=m.organization_id,
        slug=slug,
        title=body.title,
        content=body.content,
        version=body.expected_version + 1,
    )
    db.add(article)
    return _save(
        db,
        m,
        article,
        "policy.published",
        {
            "version": article.version,
            "proposal_id": str(proposal_id) if proposal_id else None,
        },
    )


@router.post("/require-review")
def require_review(ctx=Depends(employee_write)):
    db, m = ctx
    if m.role != "owner":
        raise HTTPException(403, "Only owners can require review.")
    org = db.get(Organization, m.organization_id)
    if not org.policy_review_required:
        org.policy_review_required = True
        return _save(db, m, org, "policy.review_required")
    return {"id": org.id}


@router.post("/proposals", status_code=201)
def propose(body: Publish, ctx=Depends(employee_write)):
    db, m = ctx
    _staff(m)
    _validate(db, m, body)
    item = PolicyProposal(
        organization_id=m.organization_id,
        author_id=m.user_id,
        payload=body.model_dump(mode="json"),
    )
    db.add(item)
    return _save(db, m, item, "policy.proposed")


@router.post("/proposals/{proposal_id}/{decision}")
def decide(
    proposal_id: UUID,
    decision: Literal["approve", "dismiss"],
    ctx=Depends(employee_write),
):
    db, m = ctx
    _staff(m)
    item = (
        db.query(PolicyProposal)
        .filter_by(organization_id=m.organization_id, id=proposal_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Proposal unavailable.")
    own = item.author_id == m.user_id
    if (m.role not in {"admin", "owner"} and not own) or (
        own and decision == "approve"
    ):
        raise HTTPException(403, "A different owner or administrator must approve.")
    db.delete(item)
    _record_audit(
        db,
        m.organization_id,
        m.user_id,
        "policy." + decision,
        "policy_proposals",
        str(item.id),
    )
    if decision == "dismiss":
        db.commit()
        return {"id": proposal_id}
    author = (
        db.query(OrganizationMembership)
        .filter_by(
            organization_id=m.organization_id, user_id=item.author_id, status="active"
        )
        .first()
    )
    if not author or author.role not in STAFF_ROLES:
        raise HTTPException(409, "The author no longer has publishing access.")
    active_employee(db, m.organization_id, item.author_id)
    return _publish(db, m, Publish.model_validate(item.payload), proposal_id)


_STOP = set(
    "a an and are can company do does for from how i in is it me my of on our policy policies the to what when where which who with you".split()
)


def _terms(text):
    return set(re.findall(r"\w+", text.casefold())) - _STOP


@router.post("/search")
def search(body: Message, ctx=Depends(employee_context)):
    db, m = ctx
    terms = _terms(body.text)
    results = []
    if terms:
        for article in _articles(db, m.organization_id).yield_per(50):
            title_hits = len(terms & _terms(article.title))
            passages = []
            for line, paragraph in enumerate(article.content.splitlines(), 1):
                score = len(terms & _terms(paragraph))
                if score:
                    passages.append((score, line, paragraph))
            # A title can identify the policy even when its text uses different vocabulary.
            if title_hits and not passages:
                passages = [
                    (0, n, p)
                    for n, p in enumerate(article.content.splitlines(), 1)
                    if p.strip()
                ][:1]
            for score, line, paragraph in passages:
                results.append(
                    (
                        score * 2 + title_hits,
                        article.created_at,
                        {
                            "title": article.title,
                            "version": article.version,
                            "line": line,
                            "excerpt": paragraph,
                            "id": article.id,
                            "effective_on": article.effective_on,
                            "expires_on": article.expires_on,
                        },
                    )
                )
            results = sorted(results, key=lambda result: result[:2], reverse=True)[:5]
    return {
        "checked_at": utcnow_naive().replace(tzinfo=timezone.utc),
        "matches": [result[2] for result in results],
    }


def _ticket(r):
    return {
        "id": r.id,
        "question": r.question,
        "answer": r.answer,
        "created_at": r.created_at,
        "answered_at": r.answered_at,
    }


@router.get("")
def overview(ctx=Depends(employee_context)):
    db, m = ctx
    staff = m.role in STAFF_ROLES
    tickets = db.query(HelpRequest).filter_by(organization_id=m.organization_id)
    mine = tickets.filter_by(user_id=m.user_id).order_by(HelpRequest.created_at.desc())
    queue = []
    if staff:
        pending = tickets.filter(
            HelpRequest.user_id != m.user_id, HelpRequest.answer.is_(None)
        )
        queue = [
            {**_ticket(row), "name": name}
            for row, name in pending.join(
                Employee,
                (Employee.organization_id == HelpRequest.organization_id)
                & (Employee.user_id == HelpRequest.user_id),
            )
            .with_entities(HelpRequest, Employee.full_name)
            .order_by(HelpRequest.created_at)
        ]
    history = []
    proposals = []
    if staff:
        history = [
            dict(
                slug=a.slug,
                id=a.id,
                title=a.title,
                version=a.version,
                content=a.content,
                effective_on=a.effective_on,
                expires_on=a.expires_on,
            )
            for a in db.query(PolicyArticle)
            .filter_by(organization_id=m.organization_id)
            .order_by(PolicyArticle.slug, PolicyArticle.version.desc())
        ]
        proposals = [
            dict(id=p.id, **p.payload, mine=p.author_id == m.user_id)
            for p in db.query(PolicyProposal)
            .filter_by(organization_id=m.organization_id)
            .order_by(PolicyProposal.created_at)
        ]
    return {
        "history": history,
        "proposals": proposals,
        "owner": m.role == "owner",
        "reviewer": m.role in {"owner", "admin"},
        "review_required": db.get(
            Organization, m.organization_id
        ).policy_review_required,
        "staff": staff,
        "mine": [_ticket(r) for r in mine],
        "queue": queue,
        "articles": [
            {"id": a.id, "title": a.title, "version": a.version, "content": a.content}
            for a in _articles(db, m.organization_id).order_by(PolicyArticle.title)
        ],
    }


@router.post("/requests", status_code=201)
def ask(body: Message, ctx=Depends(employee_write)):
    db, m = ctx
    pending = db.query(HelpRequest).filter_by(
        organization_id=m.organization_id, user_id=m.user_id, answer=None
    )
    if pending.filter_by(question=body.text).first():
        raise HTTPException(409, "This question is already awaiting a response.")
    if pending.count() >= 10:
        raise HTTPException(429, "You already have ten open requests.")
    ticket = HelpRequest(
        organization_id=m.organization_id, user_id=m.user_id, question=body.text
    )
    db.add(ticket)
    return _save(db, m, ticket, "help.requested")


@router.post("/requests/{ticket_id}/answer")
def answer(ticket_id: UUID, body: Message, ctx=Depends(employee_write)):
    db, m = ctx
    _staff(m)
    row = (
        db.query(HelpRequest)
        .filter_by(organization_id=m.organization_id, id=ticket_id)
        .first()
    )
    if not row or row.user_id == m.user_id:
        raise HTTPException(404, "Request not found.")
    if row.answer is not None:
        raise HTTPException(409, "This request was already answered.")
    row.answer = body.text
    row.answered_at = utcnow_naive()
    return _save(db, m, row, "help.answered")
