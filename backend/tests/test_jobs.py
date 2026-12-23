import os
import subprocess
import sys
import uuid
from contextlib import contextmanager

from app.main import app
from app.models.job_requisition import JobRequisition
from app.models.organization import AuditLog, Organization
from database import get_db
from sqlalchemy import create_engine, inspect, text
from tests.test_organizations import (
    _create_org,
    _invite_and_accept,
    _register_and_login,
)


@contextmanager
def _test_session():
    gen = app.dependency_overrides[get_db]()
    db = next(gen)
    try:
        yield db
    finally:
        gen.close()


def _sample_job_payload(**overrides):
    payload = {
        "title": "Senior Backend Engineer",
        "department": "Engineering",
        "description": "Build reliable multi-tenant APIs and data workflows for Orgix customers.",
        "skills": ["Python", "FastAPI", "python", " PostgreSQL ", "SQL"],
        "headcount": 2,
        "location": "Remote",
        "employment_type": "full_time",
        "experience_level": "senior",
        "experience_min_years": 5,
        "experience_max_years": 8,
        "salary_min": 120000,
        "salary_max": 160000,
        "salary_currency": "usd",
    }
    payload.update(overrides)
    return payload


def _setup_org_team(client, org_name="Acme Careers"):
    _, owner_headers = _register_and_login(
        client, f"owner-{uuid.uuid4().hex[:6]}@example.com", "Olivia Owner"
    )
    org = _create_org(client, owner_headers, org_name)
    hr_headers, _, _ = _invite_and_accept(
        client,
        owner_headers,
        org["id"],
        f"hr-{uuid.uuid4().hex[:6]}@example.com",
        "Hannah HR",
        "hr",
    )
    admin_headers, _, _ = _invite_and_accept(
        client,
        owner_headers,
        org["id"],
        f"admin-{uuid.uuid4().hex[:6]}@example.com",
        "Adam Admin",
        "admin",
    )
    emp_headers, _, _ = _invite_and_accept(
        client,
        owner_headers,
        org["id"],
        f"emp-{uuid.uuid4().hex[:6]}@example.com",
        "Eli Employee",
        "employee",
    )
    return org, owner_headers, admin_headers, hr_headers, emp_headers


def test_job_requisition_full_lifecycle_and_audit_trail(client):
    org, owner_headers, admin_headers, hr_headers, _ = _setup_org_team(
        client, "Helios People"
    )
    org_id = org["id"]
    org_slug = org["slug"]

    # HR creates draft requisition (skills normalized, currency uppercased, opaque draft slug, rev 1).
    create_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(),
    )
    assert create_res.status_code == 201, create_res.text
    job = create_res.json()
    job_id = job["id"]
    draft_slug = job["slug"]
    assert job["status"] == "draft"
    assert job["revision"] == 1
    assert draft_slug.startswith("draft-")
    assert "senior-backend-engineer" not in draft_slug
    assert job["skills"] == ["Python", "FastAPI", "PostgreSQL", "SQL"]
    assert job["salary_currency"] == "USD"
    assert job["public_url"] is None

    # HR edits draft.
    patch_res = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={
            "expected_revision": 1,
            "title": "Staff Backend Engineer",
            "headcount": 1,
        },
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["title"] == "Staff Backend Engineer"
    assert patch_res.json()["headcount"] == 1
    assert patch_res.json()["revision"] == 2
    assert patch_res.json()["slug"] == draft_slug

    # HR submits draft for approval.
    submit_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
        headers=hr_headers,
        json={"expected_revision": 2},
    )
    assert submit_res.status_code == 200, submit_res.text
    assert submit_res.json()["status"] == "pending_approval"
    assert submit_res.json()["revision"] == 3

    # Owner returns for edits with feedback note.
    return_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
        headers=owner_headers,
        json={
            "expected_revision": 3,
            "note": "Clarify on-call rotation and update location to Hybrid.",
        },
    )
    assert return_res.status_code == 200, return_res.text
    assert return_res.json()["status"] == "changes_requested"
    assert return_res.json()["revision"] == 4
    assert "Hybrid" in return_res.json()["review_notes"]

    # HR revises and resubmits.
    revise_res = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={"expected_revision": 4, "location": "Hybrid - Bengaluru"},
    )
    assert revise_res.status_code == 200, revise_res.text
    assert revise_res.json()["revision"] == 5
    resubmit_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
        headers=hr_headers,
        json={"expected_revision": 5},
    )
    assert resubmit_res.status_code == 200, resubmit_res.text
    assert resubmit_res.json()["status"] == "pending_approval"
    assert resubmit_res.json()["revision"] == 6

    # Admin explicitly approves (still NOT public).
    approve_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
        headers=admin_headers,
        json={"expected_revision": 6, "note": "Budget confirmed for Q1."},
    )
    assert approve_res.status_code == 200, approve_res.text
    assert approve_res.json()["status"] == "approved"
    assert approve_res.json()["revision"] == 7
    assert approve_res.json()["public_url"] is None

    # Approved job is still hidden from public board until explicitly published.
    board_before = client.get(f"/api/v1/careers/{org_slug}")
    assert board_before.status_code == 200
    assert board_before.json()["jobs"] == []
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{draft_slug}").status_code == 404
    )

    # Admin explicitly publishes -> public slug generated from approved title.
    pub_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
        headers=admin_headers,
        json={"expected_revision": 7},
    )
    assert pub_res.status_code == 200, pub_res.text
    published = pub_res.json()
    assert published["status"] == "published"
    assert published["revision"] == 8
    assert published["slug"].startswith("staff-backend-engineer-")
    assert published["slug"] != draft_slug
    assert published["published_at"] is not None
    assert f"#careers/{org_slug}/{published['slug']}" in published["public_url"]

    # Public board & detail expose ONLY sanitized fields (no auth required, no revision).
    board = client.get(f"/api/v1/careers/{org_slug}")
    assert board.status_code == 200
    board_data = board.json()
    assert board_data["applications_enabled"] is True
    assert board_data["total"] == 1
    assert set(board_data["organization"].keys()) == {
        "name",
        "slug",
        "industry",
        "description",
    }

    pub_job = board_data["jobs"][0]
    expected_public_keys = {
        "slug",
        "title",
        "department",
        "description",
        "skills",
        "headcount",
        "location",
        "employment_type",
        "experience_level",
        "experience_min_years",
        "experience_max_years",
        "salary_min",
        "salary_max",
        "salary_currency",
        "published_at",
    }
    assert set(pub_job.keys()) == expected_public_keys
    assert "Budget confirmed" not in str(pub_job)
    assert "id" not in pub_job
    assert "revision" not in pub_job
    assert "review_notes" not in pub_job

    detail = client.get(f"/api/v1/careers/{org_slug}/jobs/{published['slug']}")
    assert detail.status_code == 200
    assert set(detail.json()["job"].keys()) == expected_public_keys
    assert detail.json()["applications_enabled"] is True
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{draft_slug}").status_code == 404
    )

    # Close job -> immediately removed from public board and detail returns 404.
    close_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
        headers=owner_headers,
        json={"expected_revision": 8, "note": "Position filled."},
    )
    assert close_res.status_code == 200, close_res.text
    assert close_res.json()["status"] == "closed"
    assert close_res.json()["revision"] == 9
    assert close_res.json()["public_url"] is None

    assert client.get(f"/api/v1/careers/{org_slug}").json()["jobs"] == []
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{published['slug']}").status_code
        == 404
    )

    # Check status counts in internal list endpoint.
    listed = client.get(f"/api/v1/organizations/{org_id}/jobs", headers=hr_headers)
    assert listed.status_code == 200
    assert listed.json()["status_counts"]["closed"] == 1
    assert listed.json()["status_counts"]["published"] == 0

    # Verify audit log recorded every action cleanly.
    with _test_session() as db:
        actions = [
            row.action
            for row in db.query(AuditLog)
            .filter(
                AuditLog.organization_id == uuid.UUID(org_id),
                AuditLog.target_id == job_id,
            )
            .order_by(AuditLog.created_at.asc())
            .all()
        ]
    assert actions == [
        "job_requisition.created",
        "job_requisition.updated",
        "job_requisition.submitted",
        "job_requisition.changes_requested",
        "job_requisition.updated",
        "job_requisition.submitted",
        "job_requisition.approved",
        "job_requisition.published",
        "job_requisition.closed",
    ]


def test_job_requisition_rbac_cross_tenant_and_fresh_role_enforcement(client):
    org_a, owner_a, admin_a, hr_a, emp_a = _setup_org_team(client, "Tenant Alpha")
    _, owner_b = _register_and_login(
        client, f"ownerb-{uuid.uuid4().hex[:6]}@example.com", "Bob Owner"
    )
    org_b = _create_org(client, owner_b, "Tenant Beta")

    created = client.post(
        f"/api/v1/organizations/{org_a['id']}/jobs",
        headers=hr_a,
        json=_sample_job_payload(),
    )
    assert created.status_code == 201
    job_a = created.json()

    # Employee is denied all internal recruitment endpoints (403).
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/jobs", headers=emp_a
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}", headers=emp_a
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs",
            headers=emp_a,
            json=_sample_job_payload(),
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}",
            headers=emp_a,
            json={"expected_revision": 1, "title": "Hacked Title"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/submit",
            headers=emp_a,
            json={"expected_revision": 1},
        ).status_code
        == 403
    )

    # Cross-tenant owner gets 404 on Org A job endpoints and wrong-org public URL.
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/jobs", headers=owner_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}", headers=owner_b
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}",
            headers=owner_b,
            json={"expected_revision": 1, "title": "Cross Tenant"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/submit",
            headers=owner_b,
            json={"expected_revision": 1},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/approve",
            headers=owner_b,
            json={"expected_revision": 1},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/publish",
            headers=owner_b,
            json={"expected_revision": 1},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/close",
            headers=owner_b,
            json={"expected_revision": 1},
        ).status_code
        == 404
    )
    # Cannot access Org A job ID through Org B route either.
    assert (
        client.get(
            f"/api/v1/organizations/{org_b['id']}/jobs/{job_a['id']}", headers=owner_b
        ).status_code
        == 404
    )

    # HR submits job, then HR is forbidden from approving, returning, publishing, or closing.
    sub_res = client.post(
        f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/submit",
        headers=hr_a,
        json={"expected_revision": 1},
    )
    assert sub_res.status_code == 200
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/approve",
            headers=hr_a,
            json={"expected_revision": 2},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/request-changes",
            headers=hr_a,
            json={"expected_revision": 2, "note": "Trying to return myself."},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/publish",
            headers=hr_a,
            json={"expected_revision": 2},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/close",
            headers=hr_a,
            json={"expected_revision": 2},
        ).status_code
        == 403
    )

    # Fresh role enforcement: owner downgrades admin -> employee; admin immediately gets 403 on approve.
    members = client.get(
        f"/api/v1/organizations/{org_a['id']}/members", headers=owner_a
    ).json()
    admin_member = next(m for m in members if m["role"] == "admin")
    demote = client.patch(
        f"/api/v1/organizations/{org_a['id']}/members/{admin_member['id']}",
        headers=owner_a,
        json={"role": "employee"},
    )
    assert demote.status_code == 200
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/approve",
            headers=admin_a,
            json={"expected_revision": 2},
        ).status_code
        == 403
    )

    # Owner approves and publishes; Org B public careers slug still cannot see Org A's opening.
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/approve",
            headers=owner_a,
            json={"expected_revision": 2},
        ).status_code
        == 200
    )
    pub_res = client.post(
        f"/api/v1/organizations/{org_a['id']}/jobs/{job_a['id']}/publish",
        headers=owner_a,
        json={"expected_revision": 3},
    )
    assert pub_res.status_code == 200
    published = pub_res.json()
    assert (
        client.get(
            f"/api/v1/careers/{org_b['slug']}/jobs/{published['slug']}"
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/careers/{org_a['slug']}/jobs/{published['slug']}"
        ).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/careers/{org_a['slug']}/jobs/{job_a['slug']}").status_code
        == 404
    )


def test_job_requisition_invalid_transitions_and_validation(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Rules Corp")
    org_id = org["id"]

    # Reject extra/forbidden status field on create.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=owner_headers,
            json=_sample_job_payload(status="published"),
        ).status_code
        == 422
    )

    # Validation edge cases.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(headcount=0),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(
                salary_min=150000, salary_max=100000, salary_currency="USD"
            ),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(
                salary_min=100000, salary_max=120000, salary_currency=None
            ),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(
                salary_min=None, salary_max=None, salary_currency="USD"
            ),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(experience_min_years=6, experience_max_years=3),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(skills=[f"skill-{i}" for i in range(31)]),
        ).status_code
        == 422
    )

    # Create valid draft without salary.
    job = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(
            salary_min=None, salary_max=None, salary_currency=None
        ),
    ).json()
    job_id = job["id"]

    # Reject explicit null on required fields and inconsistent merged salary update.
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=hr_headers,
            json={"expected_revision": 1, "title": None},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=hr_headers,
            json={"expected_revision": 1, "salary_min": 50000},
        ).status_code
        == 422
    )

    # Invalid transitions from draft.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
            headers=owner_headers,
            json={"expected_revision": 1},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
            headers=owner_headers,
            json={"expected_revision": 1, "note": "Not submitted yet"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=owner_headers,
            json={"expected_revision": 1},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
            headers=owner_headers,
            json={"expected_revision": 1},
        ).status_code
        == 409
    )

    # Submit -> cannot edit, submit again, publish directly, or close while pending.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
            headers=hr_headers,
            json={"expected_revision": 1},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=owner_headers,
            json={"expected_revision": 2, "title": "Sneaky Edit While Pending"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
            headers=hr_headers,
            json={"expected_revision": 2},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=owner_headers,
            json={"expected_revision": 2},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
            headers=owner_headers,
            json={"expected_revision": 2},
        ).status_code
        == 409
    )
    # request-changes requires a non-empty note.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
            headers=owner_headers,
            json={"expected_revision": 2, "note": "  "},
        ).status_code
        == 422
    )

    # Approve -> cannot edit or approve again; can publish or close.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
            headers=owner_headers,
            json={"expected_revision": 2},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=owner_headers,
            json={"expected_revision": 3, "location": "Mars"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
            headers=owner_headers,
            json={"expected_revision": 3},
        ).status_code
        == 409
    )

    # Publish -> cannot publish again or edit.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=owner_headers,
            json={"expected_revision": 3},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=owner_headers,
            json={"expected_revision": 4},
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=owner_headers,
            json={"expected_revision": 4, "title": "Edited After Publish"},
        ).status_code
        == 409
    )

    # Close -> cannot close again or reopen via submit/publish.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
            headers=owner_headers,
            json={"expected_revision": 4},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
            headers=owner_headers,
            json={"expected_revision": 5},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=owner_headers,
            json={"expected_revision": 5},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
            headers=owner_headers,
            json={"expected_revision": 5},
        ).status_code
        == 409
    )


def test_public_careers_filtering_and_malformed_slugs(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Filter Labs")
    org_id = org["id"]
    slug = org["slug"]

    # Create two jobs: publish only one, leave the second as draft.
    pub_job = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(
            title="Frontend Designer 100%",
            department="Design",
            location="Bengaluru",
            employment_type="contract",
        ),
    ).json()
    draft_job = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(
            title="Secret Executive Role", department="Leadership", location="Remote"
        ),
    ).json()

    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{pub_job['id']}/submit",
            headers=hr_headers,
            json={"expected_revision": 1},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{pub_job['id']}/approve",
            headers=owner_headers,
            json={"expected_revision": 2},
        ).status_code
        == 200
    )
    pub_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{pub_job['id']}/publish",
        headers=owner_headers,
        json={"expected_revision": 3},
    )
    assert pub_res.status_code == 200
    published = pub_res.json()

    # Board shows only the published job with its publication-time slug.
    res = client.get(f"/api/v1/careers/{slug}")
    assert res.status_code == 200
    assert [j["slug"] for j in res.json()["jobs"]] == [published["slug"]]
    assert res.json()["departments"] == ["Design"]
    assert res.json()["locations"] == ["Bengaluru"]

    # Draft job is hidden.
    assert (
        client.get(f"/api/v1/careers/{slug}/jobs/{draft_job['slug']}").status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/careers/{slug}/jobs/{draft_job['id']}").status_code == 404
    )

    # Escaped LIKE wildcard query matches literally.
    assert (
        client.get(f"/api/v1/careers/{slug}", params={"q": "100%"}).json()["total"] == 1
    )
    assert (
        client.get(f"/api/v1/careers/{slug}", params={"q": "Secret"}).json()["total"]
        == 0
    )
    assert (
        client.get(
            f"/api/v1/careers/{slug}", params={"employment_type": "full_time"}
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            f"/api/v1/careers/{slug}", params={"employment_type": "contract"}
        ).json()["total"]
        == 1
    )

    # Unknown and malformed slugs return 404.
    assert client.get("/api/v1/careers/nonexistent-org-xyz").status_code == 404
    assert client.get("/api/v1/careers/BAD_SLUG!").status_code == 404


def test_account_deletion_handles_job_requisitions(client):
    # Surviving org unlinks deleted HR creator cleanly.
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Survive Jobs")
    job = client.post(
        f"/api/v1/organizations/{org['id']}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(),
    ).json()

    del_hr = client.post(
        "/api/v1/workspace/delete-account",
        headers=hr_headers,
        json={"password": "password123"},
    )
    assert del_hr.status_code == 204, del_hr.text

    with _test_session() as db:
        row = db.get(JobRequisition, uuid.UUID(job["id"]))
        assert row is not None
        assert row.created_by_user_id is None
        assert row.updated_by_user_id is None

    # Confirmed solo-org deletion removes its job requisitions cleanly.
    _, solo_headers = _register_and_login(
        client, f"solo-{uuid.uuid4().hex[:6]}@example.com", "Solo Owner"
    )
    solo_org = _create_org(client, solo_headers, "Solo Jobs Org")
    solo_job = client.post(
        f"/api/v1/organizations/{solo_org['id']}/jobs",
        headers=solo_headers,
        json=_sample_job_payload(),
    ).json()
    del_solo = client.post(
        "/api/v1/workspace/delete-account",
        headers=solo_headers,
        json={
            "password": "password123",
            "confirm_delete_organization_ids": [solo_org["id"]],
        },
    )
    assert del_solo.status_code == 204, del_solo.text
    with _test_session() as db:
        assert db.get(JobRequisition, uuid.UUID(solo_job["id"])) is None
        assert db.get(Organization, uuid.UUID(solo_org["id"])) is None


def test_alembic_migration_from_phase1_head_preserves_org_data(tmp_path):
    db_file = tmp_path / "phase2_migration_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = {**os.environ, "DATABASE_URL": db_url}

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "b2c3d4e5f6a7"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = create_engine(db_url)
    user_id = uuid.uuid4().hex
    org_id = uuid.uuid4().hex
    now_str = "2026-12-19 12:00:00"
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name, role, is_active, is_verified, token_version, created_at, updated_at) "
                "VALUES (:id, :email, :pw, :name, 'CANDIDATE', 1, 0, 0, :now, :now)"
            ),
            {
                "id": user_id,
                "email": "phase1@example.com",
                "pw": "hashed",
                "name": "Phase One",
                "now": now_str,
            },
        )
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, created_by_user_id, is_active, created_at, updated_at) "
                "VALUES (:id, 'Existing Org', 'existing-org-123', :uid, 1, :now, :now)"
            ),
            {"id": org_id, "uid": user_id, "now": now_str},
        )
    engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = create_engine(db_url)
    insp = inspect(engine)
    assert "job_requisitions" in set(insp.get_table_names())
    cols = {col["name"] for col in insp.get_columns("job_requisitions")}
    assert "revision" in cols
    uqs = {uq["name"] for uq in insp.get_unique_constraints("job_requisitions")}
    assert "uq_job_requisitions_org_slug" in uqs
    cks = {ck["name"] for ck in insp.get_check_constraints("job_requisitions")}
    assert "ck_job_requisitions_revision" in cks
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT slug FROM organizations WHERE id = :id"), {"id": org_id}
            ).scalar()
            == "existing-org-123"
        )
        assert conn.execute(text("SELECT COUNT(*) FROM job_requisitions")).scalar() == 0
    engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "b2c3d4e5f6a7"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(db_url)
    tables_after_down = set(inspect(engine).get_table_names())
    assert "job_requisitions" not in tables_after_down
    assert "organizations" in tables_after_down
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT name FROM organizations WHERE id = :id"), {"id": org_id}
            ).scalar()
            == "Existing Org"
        )
    engine.dispose()


def test_draft_title_not_disclosed_in_published_slug(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(
        client, "Confidential Slug Org"
    )
    org_id = org["id"]
    org_slug = org["slug"]

    created = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(title="Project Phoenix Secret Layoff Backfill"),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    draft_slug = draft["slug"]
    assert draft_slug.startswith("draft-")
    for secret_word in ("phoenix", "secret", "layoff", "backfill"):
        assert secret_word not in draft_slug

    edited = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{draft['id']}",
        headers=hr_headers,
        json={
            "expected_revision": draft["revision"],
            "title": "Senior Platform Engineer",
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["slug"] == draft_slug
    assert "platform" not in edited.json()["slug"]

    submitted = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{draft['id']}/submit",
        headers=hr_headers,
        json={"expected_revision": edited.json()["revision"]},
    )
    assert submitted.status_code == 200, submitted.text
    approved = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{draft['id']}/approve",
        headers=owner_headers,
        json={"expected_revision": submitted.json()["revision"]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["slug"] == draft_slug
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{draft_slug}").status_code == 404
    )

    published_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{draft['id']}/publish",
        headers=owner_headers,
        json={"expected_revision": approved.json()["revision"]},
    )
    assert published_res.status_code == 200, published_res.text
    published = published_res.json()
    assert published["slug"].startswith("senior-platform-engineer-")
    for secret_word in ("phoenix", "secret", "layoff", "backfill"):
        assert secret_word not in published["slug"]
        assert secret_word not in published["public_url"]

    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{published['slug']}").status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{draft_slug}").status_code == 404
    )


def test_publish_slug_collision_retries_cleanly(client, monkeypatch):
    from app.routes import jobs as jobs_routes

    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Slug Retry Org")
    org_id = org["id"]
    org_slug = org["slug"]

    def _create_and_approve(title):
        d = client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(title=title),
        ).json()
        s = client.post(
            f"/api/v1/organizations/{org_id}/jobs/{d['id']}/submit",
            headers=hr_headers,
            json={"expected_revision": d["revision"]},
        ).json()
        a = client.post(
            f"/api/v1/organizations/{org_id}/jobs/{d['id']}/approve",
            headers=owner_headers,
            json={"expected_revision": s["revision"]},
        ).json()
        return a

    first_approved = _create_and_approve("Staff Engineer")
    first_pub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{first_approved['id']}/publish",
        headers=owner_headers,
        json={"expected_revision": first_approved["revision"]},
    )
    assert first_pub.status_code == 200, first_pub.text
    existing_slug = first_pub.json()["slug"]

    second_approved = _create_and_approve("Staff Engineer")
    calls = []

    def _colliding_slugify(title: str) -> str:
        calls.append(title)
        if len(calls) == 1:
            return existing_slug
        return "staff-engineer-retry999"

    monkeypatch.setattr(jobs_routes, "_slugify_job", _colliding_slugify)

    second_pub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{second_approved['id']}/publish",
        headers=owner_headers,
        json={"expected_revision": second_approved["revision"]},
    )
    assert second_pub.status_code == 200, second_pub.text
    assert second_pub.json()["slug"] == "staff-engineer-retry999"
    assert len(calls) == 2
    assert (
        client.get(f"/api/v1/careers/{org_slug}/jobs/{existing_slug}").status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/careers/{org_slug}/jobs/staff-engineer-retry999"
        ).status_code
        == 200
    )


def test_stale_revision_conflicts_on_edits_and_all_transitions(client):
    org, owner_headers, admin_headers, hr_headers, _ = _setup_org_team(
        client, "Revision Guard Org"
    )
    org_id = org["id"]
    org_slug = org["slug"]

    job = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(),
    ).json()
    job_id = job["id"]
    assert job["revision"] == 1

    # Missing expected_revision is rejected on edit and every transition (422).
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=hr_headers,
            json={"title": "No Rev"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
            headers=hr_headers,
            json={},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit", headers=hr_headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
            headers=admin_headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
            headers=admin_headers,
            json={"note": "Needs rev"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=admin_headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close", headers=admin_headers
        ).status_code
        == 422
    )

    # Concurrent draft edit conflict: rev 1 -> rev 2, stale edit with rev 1 returns 409.
    edit1 = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={"expected_revision": 1, "headcount": 3},
    )
    assert edit1.status_code == 200
    assert edit1.json()["revision"] == 2

    stale_edit = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={"expected_revision": 1, "headcount": 99},
    )
    assert stale_edit.status_code == 409
    assert "expected revision 1" in stale_edit.json()["detail"]
    assert "current revision 2" in stale_edit.json()["detail"]

    # Empty patch still validates expected_revision and does not bump when current.
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}",
            headers=hr_headers,
            json={"expected_revision": 1},
        ).status_code
        == 409
    )
    noop_patch = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={"expected_revision": 2},
    )
    assert noop_patch.status_code == 200
    assert noop_patch.json()["revision"] == 2

    # Stale submit fails; valid submit moves rev 2 -> rev 3.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
            headers=hr_headers,
            json={"expected_revision": 1},
        ).status_code
        == 409
    )
    sub1 = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
        headers=hr_headers,
        json={"expected_revision": 2},
    )
    assert sub1.status_code == 200
    assert sub1.json()["revision"] == 3

    # Admin viewed rev 3, but job is returned, revised (salary jump!), and resubmitted as rev 6.
    ret = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
        headers=owner_headers,
        json={"expected_revision": 3, "note": "Adjust compensation band."},
    )
    assert ret.status_code == 200 and ret.json()["revision"] == 4
    revise = client.patch(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}",
        headers=hr_headers,
        json={"expected_revision": 4, "salary_min": 250000, "salary_max": 350000},
    )
    assert revise.status_code == 200 and revise.json()["revision"] == 5
    resub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/submit",
        headers=hr_headers,
        json={"expected_revision": 5},
    )
    assert resub.status_code == 200 and resub.json()["revision"] == 6

    # Stale approval / return using rev 3 must fail with 409 even though status is pending_approval again.
    stale_approve = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
        headers=admin_headers,
        json={"expected_revision": 3, "note": "Approving old submission"},
    )
    assert stale_approve.status_code == 409
    assert "expected revision 3" in stale_approve.json()["detail"]
    assert "current revision 6" in stale_approve.json()["detail"]
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes",
            headers=admin_headers,
            json={"expected_revision": 3, "note": "Returning old submission"},
        ).status_code
        == 409
    )

    # Still pending at rev 6 until reviewed.
    current = client.get(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}", headers=admin_headers
    ).json()
    assert current["status"] == "pending_approval"
    assert current["revision"] == 6

    # Approve rev 6 -> rev 7, stale publish fails, valid publish -> rev 8.
    approved = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/approve",
        headers=admin_headers,
        json={"expected_revision": 6},
    )
    assert approved.status_code == 200 and approved.json()["revision"] == 7
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
            headers=admin_headers,
            json={"expected_revision": 6},
        ).status_code
        == 409
    )
    pub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/publish",
        headers=admin_headers,
        json={"expected_revision": 7},
    )
    assert pub.status_code == 200 and pub.json()["revision"] == 8

    # Stale close fails; valid close -> rev 9.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
            headers=owner_headers,
            json={"expected_revision": 7},
        ).status_code
        == 409
    )
    closed = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{job_id}/close",
        headers=owner_headers,
        json={"expected_revision": 8},
    )
    assert closed.status_code == 200 and closed.json()["revision"] == 9
    assert client.get(f"/api/v1/careers/{org_slug}").json()["jobs"] == []


def test_job_requisitions_and_public_careers_pagination_deterministic(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Pagination Org")
    org_id = org["id"]
    org_slug = org["slug"]

    published_slugs = set()
    all_ids = set()
    for i in range(30):
        created = client.post(
            f"/api/v1/organizations/{org_id}/jobs",
            headers=hr_headers,
            json=_sample_job_payload(title=f"Role Number {i:02d}"),
        )
        assert created.status_code == 201, created.text
        job = created.json()
        all_ids.add(job["id"])
        if i < 25:
            sub = client.post(
                f"/api/v1/organizations/{org_id}/jobs/{job['id']}/submit",
                headers=hr_headers,
                json={"expected_revision": 1},
            ).json()
            app_res = client.post(
                f"/api/v1/organizations/{org_id}/jobs/{job['id']}/approve",
                headers=owner_headers,
                json={"expected_revision": sub["revision"]},
            ).json()
            pub = client.post(
                f"/api/v1/organizations/{org_id}/jobs/{job['id']}/publish",
                headers=owner_headers,
                json={"expected_revision": app_res["revision"]},
            ).json()
            published_slugs.add(pub["slug"])

    # Staff pagination across 30 total items (page size 20).
    p1 = client.get(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        params={"skip": 0, "limit": 20},
    ).json()
    p2 = client.get(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        params={"skip": 20, "limit": 20},
    ).json()
    assert p1["total"] == 30 and len(p1["items"]) == 20
    assert p2["total"] == 30 and len(p2["items"]) == 10
    p1_ids = {item["id"] for item in p1["items"]}
    p2_ids = {item["id"] for item in p2["items"]}
    assert p1_ids.isdisjoint(p2_ids)
    assert (p1_ids | p2_ids) == all_ids

    # Public pagination across 25 published openings (page size 20).
    pub_p1 = client.get(
        f"/api/v1/careers/{org_slug}", params={"skip": 0, "limit": 20}
    ).json()
    pub_p2 = client.get(
        f"/api/v1/careers/{org_slug}", params={"skip": 20, "limit": 20}
    ).json()
    assert pub_p1["total"] == 25 and len(pub_p1["jobs"]) == 20
    assert pub_p2["total"] == 25 and len(pub_p2["jobs"]) == 5
    s1 = {j["slug"] for j in pub_p1["jobs"]}
    s2 = {j["slug"] for j in pub_p2["jobs"]}
    assert s1.isdisjoint(s2)
    assert (s1 | s2) == published_slugs
