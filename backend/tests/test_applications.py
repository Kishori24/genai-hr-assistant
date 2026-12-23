import os
import subprocess
import sys
import uuid
from contextlib import contextmanager

import pytest
from app.main import app
from app.models.candidate import Candidate
from app.models.job_application import JobApplication
from app.models.job_requisition import JobRequisition
from app.models.organization import AuditLog, Organization
from app.models.user import User
from database import get_db
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from tests.test_jobs import _sample_job_payload, _setup_org_team
from tests.test_organizations import _create_org, _register_and_login


@contextmanager
def _test_session():
    gen = app.dependency_overrides[get_db]()
    db = next(gen)
    try:
        yield db
    finally:
        gen.close()


def _create_candidate_profile(client, headers, **overrides):
    payload = {
        "skills": ["Python", "FastAPI", "SQL"],
        "experience_years": 6,
        "education": "B.Tech Computer Science",
        "phone_number": "+91-9876543210",
        "location": "Bengaluru, India",
        "bio": "PRIVATE_BIO_MUST_NOT_LEAK",
        "github_url": "https://github.com/private-user",
        "linkedin_url": "https://linkedin.com/in/private-user",
        "portfolio_url": "https://private-portfolio.example.com",
    }
    payload.update(overrides)
    res = client.post("/api/v1/candidates/profile", headers=headers, json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _publish_job(client, org_id, owner_headers, hr_headers, **overrides):
    draft = client.post(
        f"/api/v1/organizations/{org_id}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(**overrides),
    )
    assert draft.status_code == 201, draft.text
    d = draft.json()
    sub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{d['id']}/submit",
        headers=hr_headers,
        json={"expected_revision": d["revision"]},
    )
    assert sub.status_code == 200, sub.text
    app_res = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{d['id']}/approve",
        headers=owner_headers,
        json={"expected_revision": sub.json()["revision"]},
    )
    assert app_res.status_code == 200, app_res.text
    pub = client.post(
        f"/api/v1/organizations/{org_id}/jobs/{d['id']}/publish",
        headers=owner_headers,
        json={"expected_revision": app_res.json()["revision"]},
    )
    assert pub.status_code == 200, pub.text
    return pub.json()


def _consent(preview):
    return {
        "consent_accepted": True,
        "consent_version": preview["consent_version"],
        "preview_token": preview["preview_token"],
    }


def _review(client, org, job, headers):
    preview = client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    return _consent(preview.json())


def test_application_full_flow_privacy_and_sanitized_audit(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Helios Hiring")
    job = _publish_job(
        client, org["id"], owner_headers, hr_headers, title="Backend Platform Engineer"
    )

    cand_email = f"cand-{uuid.uuid4().hex[:6]}@example.com"
    cand_user, cand_headers = _register_and_login(client, cand_email, "Priya Candidate")
    cand_profile = _create_candidate_profile(client, cand_headers)

    # Also store private resume_text & overall_score on the DB row to verify staff never sees them.
    with _test_session() as db:
        crow = db.get(Candidate, uuid.UUID(cand_profile["id"]))
        crow.resume_path = "/private/resumes/priya.pdf"
        crow.resume_text = "PRIVATE_RESUME_TEXT_NEVER_SHARE"
        crow.overall_score = 92.5
        db.commit()

    # Logged-out requests to preview, submit, and My applications require auth.
    assert client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview"
    ).status_code in (401, 403)
    assert client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        json={"consent_accepted": True},
    ).status_code in (401, 403)
    assert client.get("/api/v1/applications/me").status_code in (401, 403)

    # Authenticated preview exposes ONLY limited job-relevant fields.
    prev = client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
        headers=cand_headers,
    )
    assert prev.status_code == 200, prev.text
    prev_data = prev.json()
    assert prev_data["profile_ready"] is True
    assert prev_data["already_applied"] is False
    assert set(prev_data["shared_preview"].keys()) == {
        "full_name",
        "email",
        "skills",
        "experience_years",
        "education",
        "location",
    }
    for secret_val in (
        "+91-9876543210",
        "PRIVATE_BIO_MUST_NOT_LEAK",
        "PRIVATE_RESUME_TEXT_NEVER_SHARE",
        "/private/resumes/priya.pdf",
        "private-portfolio.example.com",
        "github.com/private-user",
        "linkedin.com/in/private-user",
        "92.5",
    ):
        assert secret_val not in prev.text

    # Consent must be explicitly true.
    assert (
        client.post(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
            headers=cand_headers,
            json={**_consent(prev_data), "consent_accepted": False},
        ).status_code
        == 422
    )

    # Extra/forbidden status injection rejected.
    assert (
        client.post(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
            headers=cand_headers,
            json={**_consent(prev_data), "status": "shortlist_review"},
        ).status_code
        == 422
    )

    # Submit valid application.
    sub = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand_headers,
        json={
            **_consent(prev_data),
            "cover_note": "Excited about reliable multi-tenant APIs.",
        },
    )
    assert sub.status_code == 201, sub.text
    app_data = sub.json()
    app_id = app_data["id"]
    assert app_data["status"] == "applied"
    assert app_data["organization_name"] == "Helios Hiring"
    assert app_data["job_title"] == "Backend Platform Engineer"
    assert app_data["applicant_email"] == cand_email
    assert app_data["skills"] == ["Python", "FastAPI", "SQL"]
    assert app_data["experience_years"] == 6
    assert app_data["education"] == "B.Tech Computer Science"
    assert app_data["location"] == "Bengaluru, India"
    assert "cover_note" in app_data["shared_fields"]
    assert "status_updated_by_name" not in app_data
    assert "job_requisition_id" not in app_data

    # Preview now reflects already_applied=True.
    prev_after = client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
        headers=cand_headers,
    )
    assert prev_after.status_code == 200
    assert prev_after.json()["already_applied"] is True
    assert prev_after.json()["existing_application"]["status"] == "applied"

    # My applications returns strictly the candidate's own applications.
    mine = client.get("/api/v1/applications/me", headers=cand_headers)
    assert mine.status_code == 200
    assert mine.json()["total"] == 1
    assert mine.json()["items"][0]["id"] == app_id

    # Staff review queue sees consented snapshot ONLY (no private candidate profile fields).
    queue = client.get(
        f"/api/v1/organizations/{org['id']}/applications", headers=hr_headers
    )
    assert queue.status_code == 200, queue.text
    qdata = queue.json()
    assert qdata["total"] == 1
    assert qdata["status_counts"] == {
        "applied": 1,
        "screening": 0,
        "shortlist_review": 0,
    }
    item = qdata["items"][0]
    assert item["next_status"] == "screening"
    assert item["revision"] == 1
    assert "applicant_user_id" not in item
    assert "candidate_id" not in item
    for secret_val in (
        "+91-9876543210",
        "PRIVATE_BIO_MUST_NOT_LEAK",
        "PRIVATE_RESUME_TEXT_NEVER_SHARE",
        "/private/resumes/priya.pdf",
        "private-portfolio.example.com",
        "github.com/private-user",
        "linkedin.com/in/private-user",
        "92.5",
    ):
        assert secret_val not in queue.text

    # HR moves Applied -> Screening.
    s1 = client.post(
        f"/api/v1/organizations/{org['id']}/applications/{app_id}/stage",
        headers=hr_headers,
        json={"expected_revision": 1, "status": "screening"},
    )
    assert s1.status_code == 200, s1.text
    assert s1.json()["status"] == "screening"
    assert s1.json()["revision"] == 2
    assert s1.json()["next_status"] == "shortlist_review"

    # Owner moves Screening -> Shortlist Review.
    s2 = client.post(
        f"/api/v1/organizations/{org['id']}/applications/{app_id}/stage",
        headers=owner_headers,
        json={"expected_revision": 2, "status": "shortlist_review"},
    )
    assert s2.status_code == 200, s2.text
    assert s2.json()["status"] == "shortlist_review"
    assert s2.json()["revision"] == 3
    assert s2.json()["next_status"] is None

    # Candidate sees updated status in My applications (without staff reviewer name).
    mine2 = client.get("/api/v1/applications/me", headers=cand_headers).json()
    assert mine2["items"][0]["status"] == "shortlist_review"
    assert "Olivia Owner" not in str(mine2)

    # Audit log contains sanitized mutations with zero PII.
    with _test_session() as db:
        logs = (
            db.query(AuditLog)
            .filter(
                AuditLog.organization_id == uuid.UUID(org["id"]),
                AuditLog.target_type == "job_application",
                AuditLog.target_id == app_id,
            )
            .order_by(AuditLog.created_at.asc())
            .all()
        )
    assert [l.action for l in logs] == [
        "job_application.submitted",
        "job_application.stage_changed",
        "job_application.stage_changed",
    ]
    assert logs[0].actor_user_id is None
    assert all(log.actor_user_id is not None for log in logs[1:])
    # Simulate an older submission audit that recorded a global actor link.
    with _test_session() as db:
        user = db.get(User, uuid.UUID(cand_user["id"]))
        user.full_name = "Unreviewed Live Name"
        db.get(AuditLog, logs[0].id).actor_user_id = user.id
        db.commit()
    audit = client.get(
        f"/api/v1/organizations/{org['id']}/audit-logs", headers=hr_headers
    )
    assert audit.status_code == 200
    assert cand_user["id"] not in audit.text
    assert "Unreviewed Live Name" not in audit.text
    entries = {row["id"]: row for row in audit.json()}
    submission = entries[str(logs[0].id)]
    assert submission["actor_user_id"] is None and submission["actor_name"] is None
    assert entries[str(logs[1].id)]["actor_name"] == "Hannah HR"
    for log in logs:
        serialized = str(log.metadata_json)
        for pii in (
            cand_email,
            "Priya Candidate",
            "Excited about reliable",
            "Bengaluru",
            "Python",
            "+91-",
        ):
            assert pii not in serialized


def test_submission_requires_matching_preview_and_renewed_consent(client):
    _, owner = _register_and_login(client, "owner@example.com")
    org = _create_org(client, owner)
    job = _publish_job(client, org["id"], owner, owner)
    other = _publish_job(client, org["id"], owner, owner, title="Second role")
    user, headers = _register_and_login(client, "applicant@example.com")
    _create_candidate_profile(client, headers)
    url = f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications"
    initial = _review(client, org, job, headers)
    for key in initial:
        incomplete = {k: v for k, v in initial.items() if k != key}
        assert client.post(url, headers=headers, json=incomplete).status_code == 422
    for bad in ("true", 1, False):
        assert (
            client.post(
                url, headers=headers, json={**initial, "consent_accepted": bad}
            ).status_code
            == 422
        )
    wrong_job = _review(client, org, other, headers)
    assert client.post(url, headers=headers, json=wrong_job).status_code == 409

    def edit(**fields):
        assert (
            client.put(
                "/api/v1/candidates/profile/me", headers=headers, json=fields
            ).status_code
            == 200
        )

    edit(location="New city")
    conflict = client.post(url, headers=headers, json=initial)
    assert conflict.status_code == 409 and "consent again" in conflict.text
    refreshed = _review(client, org, job, headers)
    with _test_session() as db:
        db.get(User, uuid.UUID(user["id"])).full_name = "New name"
        db.commit()
    assert client.post(url, headers=headers, json=refreshed).status_code == 409
    with _test_session() as db:
        assert db.query(JobApplication).count() == 0
        assert (
            db.query(AuditLog).filter_by(action="job_application.submitted").count()
            == 0
        )

    renewed = _review(client, org, job, headers)
    edit(bio="Private change only")
    submitted = client.post(url, headers=headers, json=renewed)
    assert submitted.status_code == 201
    edit(location="Later city")
    queue = client.get(f"/api/v1/organizations/{org['id']}/applications", headers=owner)
    item = queue.json()["items"][0]
    assert (item["applicant_full_name"], item["location"]) == ("New name", "New city")
    assert "Private change only" not in queue.text and "preview_token" not in queue.text


def test_mismatched_legacy_application_hidden_from_every_join(client):
    _, owner = _register_and_login(client, "owner@example.com")
    org = _create_org(client, owner, "Original")
    other = _create_org(client, owner, "Other")
    job = _publish_job(client, org["id"], owner, owner)
    _, candidate = _register_and_login(client, "applicant@example.com")
    _create_candidate_profile(client, candidate)
    submitted = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=candidate,
        json=_review(client, org, job, candidate),
    ).json()
    # The in-memory test connection has SQLite FK checks off, mimicking a legacy bad row.
    with _test_session() as db:
        db.get(JobApplication, uuid.UUID(submitted["id"])).organization_id = uuid.UUID(
            other["id"]
        )
        db.commit()
    assert client.get("/api/v1/applications/me", headers=candidate).json()["total"] == 0
    preview = client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
        headers=candidate,
    )
    assert not preview.json()["already_applied"]
    for tenant in (org, other):
        base = f"/api/v1/organizations/{tenant['id']}/applications"
        queue = client.get(base, headers=owner).json()
        assert queue["total"] == 0 and queue["items"] == [] and queue["jobs"] == []
        assert sum(queue["status_counts"].values()) == 0
        detail = f"{base}/{submitted['id']}"
        assert client.get(detail, headers=owner).status_code == 404
        assert (
            client.post(
                f"{detail}/stage",
                headers=owner,
                json={"expected_revision": 1, "status": "screening"},
            ).status_code
            == 404
        )


def test_duplicate_prevention_profile_required_and_closed_or_draft_jobs(client):
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Guards Org")
    draft = client.post(
        f"/api/v1/organizations/{org['id']}/jobs",
        headers=hr_headers,
        json=_sample_job_payload(title="Confidential Unlisted Role"),
    ).json()
    job = _publish_job(client, org["id"], owner_headers, hr_headers, title="Open Role")

    # Draft job is 404 on preview and submit.
    _, cand_headers = _register_and_login(
        client, f"c-{uuid.uuid4().hex[:6]}@example.com", "Alex Applicant"
    )
    assert (
        client.get(
            f"/api/v1/careers/{org['slug']}/jobs/{draft['slug']}/apply-preview",
            headers=cand_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/careers/{org['slug']}/jobs/{draft['slug']}/applications",
            headers=cand_headers,
            json={
                "consent_accepted": True,
                "consent_version": "v1",
                "preview_token": "0" * 64,
            },
        ).status_code
        == 404
    )

    # Without candidate profile -> profile_ready=False on preview, 409 on submit.
    prev_no_prof = client.get(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
        headers=cand_headers,
    )
    assert prev_no_prof.status_code == 200
    assert prev_no_prof.json()["profile_ready"] is False
    assert (
        client.post(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
            headers=cand_headers,
            json=_consent(prev_no_prof.json()),
        ).status_code
        == 409
    )

    # Create profile and apply once -> 201; duplicate apply -> 409.
    _create_candidate_profile(client, cand_headers)
    first = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand_headers,
        json=_review(client, org, job, cand_headers),
    )
    assert first.status_code == 201
    dup = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand_headers,
        json=_review(client, org, job, cand_headers),
    )
    assert dup.status_code == 409

    # DB unique constraint directly blocks duplicate (job_requisition_id, applicant_user_id).
    with _test_session() as db:
        orig = db.get(JobApplication, uuid.UUID(first.json()["id"]))
        with pytest.raises(IntegrityError):
            db.add(
                JobApplication(
                    organization_id=orig.organization_id,
                    job_requisition_id=orig.job_requisition_id,
                    applicant_user_id=orig.applicant_user_id,
                    applicant_full_name="Dup",
                    applicant_email="dup@example.com",
                    skills=[],
                    experience_years=0,
                    consent_given=True,
                    consent_version="v1",
                    shared_fields=["full_name", "email"],
                    status="applied",
                    revision=1,
                )
            )
            db.flush()
        db.rollback()

    # Close job -> new candidate gets 409 on both preview and submit; existing applicant still sees My applications.
    close_res = client.post(
        f"/api/v1/organizations/{org['id']}/jobs/{job['id']}/close",
        headers=owner_headers,
        json={"expected_revision": job["revision"]},
    )
    assert close_res.status_code == 200

    _, cand2_headers = _register_and_login(
        client, f"c2-{uuid.uuid4().hex[:6]}@example.com", "Late Applicant"
    )
    _create_candidate_profile(client, cand2_headers)
    assert (
        client.get(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/apply-preview",
            headers=cand2_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
            headers=cand2_headers,
            json=_consent(prev_no_prof.json()),
        ).status_code
        == 409
    )

    # First applicant still sees their application with job_status == "closed".
    mine = client.get("/api/v1/applications/me", headers=cand_headers).json()
    assert mine["total"] == 1
    assert mine["items"][0]["job_status"] == "closed"


def test_user_cross_tenant_rbac_and_stage_guardrails(client):
    org_a, owner_a, admin_a, hr_a, emp_a = _setup_org_team(client, "Alpha Talent")
    _, owner_b = _register_and_login(
        client, f"ob-{uuid.uuid4().hex[:6]}@example.com", "Bob Owner"
    )
    org_b = _create_org(client, owner_b, "Beta Talent")
    job_a = _publish_job(client, org_a["id"], owner_a, hr_a, title="Data Analyst")

    _, cand_a = _register_and_login(
        client, f"ca-{uuid.uuid4().hex[:6]}@example.com", "Alice Cand"
    )
    _create_candidate_profile(client, cand_a)
    _, cand_b = _register_and_login(
        client, f"cb-{uuid.uuid4().hex[:6]}@example.com", "Ben Cand"
    )
    _create_candidate_profile(client, cand_b)

    app_a = client.post(
        f"/api/v1/careers/{org_a['slug']}/jobs/{job_a['slug']}/applications",
        headers=cand_a,
        json=_review(client, org_a, job_a, cand_a),
    ).json()

    # User isolation: Candidate B sees zero applications and already_applied=False.
    assert client.get("/api/v1/applications/me", headers=cand_b).json()["total"] == 0
    assert (
        client.get(
            f"/api/v1/careers/{org_a['slug']}/jobs/{job_a['slug']}/apply-preview",
            headers=cand_b,
        ).json()["already_applied"]
        is False
    )

    # Employee role is forbidden (403).
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/applications", headers=emp_a
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}",
            headers=emp_a,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=emp_a,
            json={"expected_revision": 1, "status": "screening"},
        ).status_code
        == 403
    )

    # Cross-tenant owner gets 404.
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/applications", headers=owner_b
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}",
            headers=owner_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_b['id']}/applications/{app_a['id']}",
            headers=owner_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_b['id']}/applications",
            headers=owner_b,
            params={"job_id": job_a["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=owner_b,
            json={"expected_revision": 1, "status": "screening"},
        ).status_code
        == 404
    )

    # Stage guardrails: no skipping, no backward/invalid stages, no hiring/rejection automation.
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=hr_a,
            json={"expected_revision": 1, "status": "shortlist_review"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=hr_a,
            json={"expected_revision": 1, "status": "hired"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=hr_a,
            json={"expected_revision": 1, "status": "rejected"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=hr_a,
            json={"expected_revision": 1, "status": "applied"},
        ).status_code
        == 422
    )

    # Fresh role downgrade (admin -> employee) immediately blocks stage transition.
    members = client.get(
        f"/api/v1/organizations/{org_a['id']}/members", headers=owner_a
    ).json()
    admin_member = next(m for m in members if m["role"] == "admin")
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}/members/{admin_member['id']}",
            headers=owner_a,
            json={"role": "employee"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=admin_a,
            json={"expected_revision": 1, "status": "screening"},
        ).status_code
        == 403
    )

    # Stale expected_revision rejected after stage move.
    moved = client.post(
        f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
        headers=hr_a,
        json={"expected_revision": 1, "status": "screening"},
    )
    assert moved.status_code == 200
    assert moved.json()["revision"] == 2
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=owner_a,
            json={"expected_revision": 1, "status": "shortlist_review"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/applications/{app_a['id']}/stage",
            headers=owner_a,
            json={"expected_revision": 2, "status": "screening"},
        ).status_code
        == 409
    )


def test_account_deletion_and_solo_org_safety_with_applications(client):
    # 1. Surviving org: deleting applicant removes their snapshot; deleting HR reviewer unlinks reviewer FK.
    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Survive Apps")
    job = _publish_job(
        client, org["id"], owner_headers, hr_headers, title="Product Designer"
    )

    _, cand1 = _register_and_login(
        client, f"del1-{uuid.uuid4().hex[:6]}@example.com", "Delete Me"
    )
    _create_candidate_profile(client, cand1)
    _, cand2 = _register_and_login(
        client, f"keep2-{uuid.uuid4().hex[:6]}@example.com", "Keep Me"
    )
    _create_candidate_profile(client, cand2)

    app1 = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand1,
        json=_review(client, org, job, cand1),
    ).json()
    app2 = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand2,
        json=_review(client, org, job, cand2),
    ).json()
    # HR reviews app2.
    assert (
        client.post(
            f"/api/v1/organizations/{org['id']}/applications/{app2['id']}/stage",
            headers=hr_headers,
            json={"expected_revision": 1, "status": "screening"},
        ).status_code
        == 200
    )

    # Delete applicant 1 -> app1 removed cleanly; app2 remains.
    assert (
        client.post(
            "/api/v1/workspace/delete-account",
            headers=cand1,
            json={"password": "password123"},
        ).status_code
        == 204
    )
    with _test_session() as db:
        assert db.get(JobApplication, uuid.UUID(app1["id"])) is None
        kept = db.get(JobApplication, uuid.UUID(app2["id"]))
        assert kept is not None
        assert kept.status_updated_by_user_id is not None

    # Delete HR reviewer -> app2 preserved with status_updated_by_user_id unlinked.
    assert (
        client.post(
            "/api/v1/workspace/delete-account",
            headers=hr_headers,
            json={"password": "password123"},
        ).status_code
        == 204
    )
    with _test_session() as db:
        kept = db.get(JobApplication, uuid.UUID(app2["id"]))
        assert kept is not None
        assert kept.status_updated_by_user_id is None

    # 2. Confirmed solo-org deletion removes applications, jobs, and org cleanly.
    _, solo_headers = _register_and_login(
        client, f"solo-app-{uuid.uuid4().hex[:6]}@example.com", "Solo Owner"
    )
    solo_org = _create_org(client, solo_headers, "Solo Apps Org")
    solo_job = _publish_job(
        client, solo_org["id"], solo_headers, solo_headers, title="Solo Role"
    )
    _, solo_cand = _register_and_login(
        client, f"sc-{uuid.uuid4().hex[:6]}@example.com", "Solo Cand"
    )
    _create_candidate_profile(client, solo_cand)
    solo_app = client.post(
        f"/api/v1/careers/{solo_org['slug']}/jobs/{solo_job['slug']}/applications",
        headers=solo_cand,
        json=_review(client, solo_org, solo_job, solo_cand),
    ).json()

    unconfirmed = client.post(
        "/api/v1/workspace/delete-account",
        headers=solo_headers,
        json={"password": "password123"},
    )
    assert unconfirmed.status_code == 409
    assert "job applications" in unconfirmed.json()["detail"]

    confirmed = client.post(
        "/api/v1/workspace/delete-account",
        headers=solo_headers,
        json={
            "password": "password123",
            "confirm_delete_organization_ids": [solo_org["id"]],
        },
    )
    assert confirmed.status_code == 204
    with _test_session() as db:
        assert db.get(JobApplication, uuid.UUID(solo_app["id"])) is None
        assert db.get(JobRequisition, uuid.UUID(solo_job["id"])) is None
        assert db.get(Organization, uuid.UUID(solo_org["id"])) is None


def test_submit_locks_user_then_org_in_global_order(client, monkeypatch):
    from app.routes import applications as app_routes

    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Lock Order Org")
    job = _publish_job(
        client, org["id"], owner_headers, hr_headers, title="Systems Engineer"
    )
    _, cand_headers = _register_and_login(
        client, f"lock-{uuid.uuid4().hex[:6]}@example.com", "Lock Tester"
    )
    _create_candidate_profile(client, cand_headers)

    events = []
    real_lock_user = app_routes._lock_user
    real_lock_org = app_routes._lock_organization

    def spy_lock_user(db, user_id):
        events.append("user")
        return real_lock_user(db, user_id)

    def spy_lock_org(db, org_id):
        events.append("org")
        return real_lock_org(db, org_id)

    monkeypatch.setattr(app_routes, "_lock_user", spy_lock_user)
    monkeypatch.setattr(app_routes, "_lock_organization", spy_lock_org)

    res = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand_headers,
        json=_review(client, org, job, cand_headers),
    )
    assert res.status_code == 201, res.text
    assert events == ["user", "org"]


def test_alembic_migration_c3d4e5f6a7b8_to_d4e5f6a7b8c9(tmp_path):
    db_file = tmp_path / "phase2_apps_migration.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = {**os.environ, "DATABASE_URL": db_url}

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "c3d4e5f6a7b8"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = create_engine(db_url)
    user_id = uuid.uuid4().hex
    org_id = uuid.uuid4().hex
    job_id = uuid.uuid4().hex
    now_str = "2026-12-19 18:00:00"
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name, role, is_active, is_verified, token_version, created_at, updated_at) "
                "VALUES (:id, 'migr@example.com', 'hashed', 'Migr User', 'CANDIDATE', 1, 0, 0, :now, :now)"
            ),
            {"id": user_id, "now": now_str},
        )
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, created_by_user_id, is_active, created_at, updated_at) "
                "VALUES (:id, 'Migr Org', 'migr-org-123', :uid, 1, :now, :now)"
            ),
            {"id": org_id, "uid": user_id, "now": now_str},
        )
        conn.execute(
            text(
                "INSERT INTO job_requisitions (id, organization_id, slug, title, description, skills, headcount, location, employment_type, experience_level, status, revision, created_at, updated_at) "
                "VALUES (:id, :oid, 'role-1234', 'Role One', 'A long enough description for testing migration.', '[]', 1, 'Remote', 'full_time', 'mid', 'published', 1, :now, :now)"
            ),
            {"id": job_id, "oid": org_id, "now": now_str},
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
    assert "job_applications" in set(insp.get_table_names())
    uqs = {uq["name"] for uq in insp.get_unique_constraints("job_applications")}
    assert "uq_job_applications_job_user" in uqs
    cks = {ck["name"] for ck in insp.get_check_constraints("job_applications")}
    assert "ck_job_applications_status" in cks
    assert "ck_job_applications_exp_years" in cks
    assert "ck_job_applications_revision" in cks
    fk = next(
        fk
        for fk in insp.get_foreign_keys("job_applications")
        if fk["name"] == "fk_job_applications_org_job"
    )
    assert fk["constrained_columns"] == ["organization_id", "job_requisition_id"]
    assert fk["referred_columns"] == ["organization_id", "id"]
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        assert (
            conn.execute(
                text("SELECT slug FROM job_requisitions WHERE id = :id"), {"id": job_id}
            ).scalar()
            == "role-1234"
        )
        assert conn.execute(text("SELECT COUNT(*) FROM job_applications")).scalar() == 0
        other_id = uuid.uuid4()
        conn.execute(
            Organization.__table__.insert().values(
                id=other_id, name="Other", slug="other"
            )
        )
        insert = JobApplication.__table__.insert().values(
            job_requisition_id=uuid.UUID(job_id),
            applicant_user_id=uuid.UUID(user_id),
            applicant_full_name="Test",
            applicant_email="test@example.com",
        )
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.execute(insert.values(organization_id=other_id))
        conn.execute(insert.values(organization_id=uuid.UUID(org_id)))
    engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "c3d4e5f6a7b8"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert "job_applications" not in tables
    assert "uq_job_requisitions_org_id" not in {
        i["name"] for i in inspect(engine).get_indexes("job_requisitions")
    }
    assert "job_requisitions" in tables
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT slug FROM job_requisitions WHERE id = :id"), {"id": job_id}
            ).scalar()
            == "role-1234"
        )
    engine.dispose()


def test_submit_integrity_error_race_returns_409(client, monkeypatch):
    from app.routes import applications as app_routes
    from sqlalchemy.orm import Session as OrmSession

    org, owner_headers, _, hr_headers, _ = _setup_org_team(client, "Race Org")
    job = _publish_job(
        client, org["id"], owner_headers, hr_headers, title="Reliability Engineer"
    )
    _, cand_headers = _register_and_login(
        client, f"race-{uuid.uuid4().hex[:6]}@example.com", "Race Cand"
    )
    _create_candidate_profile(client, cand_headers)

    orig_flush = OrmSession.flush
    triggered = {"done": False}

    def racing_flush(self, *args, **kwargs):
        if not triggered["done"] and any(
            isinstance(obj, JobApplication) for obj in self.new
        ):
            triggered["done"] = True
            raise IntegrityError(
                "INSERT INTO job_applications ...",
                {},
                Exception("UNIQUE constraint failed"),
            )
        return orig_flush(self, *args, **kwargs)

    # Confirm route cleanly converts unique-constraint IntegrityError into 409 without leaking 500.
    monkeypatch.setattr(OrmSession, "flush", racing_flush)
    res = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=cand_headers,
        json=_review(client, org, job, cand_headers),
    )
    assert triggered["done"] is True
    assert res.status_code == 409
    assert "already applied" in res.json()["detail"].lower()
    with _test_session() as db:
        assert (
            db.query(JobApplication)
            .filter(JobApplication.job_requisition_id == uuid.UUID(job["id"]))
            .count()
            == 0
        )
