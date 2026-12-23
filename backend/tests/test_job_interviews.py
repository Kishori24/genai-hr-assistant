import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from app.models import (
    AuditLog,
    InterviewScorecard,
    JobApplication,
    JobInterview,
    JobRequisition,
    Organization,
    OrganizationMembership,
    User,
)
from app.models.organization import utcnow_naive
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from tests.test_applications import (
    _create_candidate_profile,
    _publish_job,
    _review,
    _test_session,
)
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org, _register_and_login

MINE = "/api/v1/applications/me"
DELETE = "/api/v1/workspace/delete-account"
SCORECARD = {
    "role_skills": 4,
    "role_skills_evidence": "Private observation: implemented a SQL join.",
    "problem_solving": 3,
    "problem_solving_evidence": "Tested the empty-input case.",
    "communication": 5,
    "communication_evidence": "Explained the trade-offs in the design.",
}


def _apply(client, org, job, applicant):
    response = client.post(
        f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
        headers=applicant,
        json=_review(client, org, job, applicant),
    )
    assert response.status_code == 201, response.text
    return f"/api/v1/organizations/{org['id']}/applications/{response.json()['id']}"


def _shortlist(client, path, staff):
    for revision, stage in enumerate(["screening", "shortlist_review"], start=1):
        response = client.post(
            f"{path}/stage",
            headers=staff,
            json={"status": stage, "expected_revision": revision},
        )
        assert response.status_code == 200, response.text
    return f"{path}/interviews"


def _slot(interviewer_id, start=None, revision=3):
    start = start or datetime.now(timezone.utc).replace(microsecond=0) + timedelta(
        days=2
    )
    return {
        "interviewer_user_id": interviewer_id,
        "expected_revision": revision,
        "starts_at": start.astimezone(
            timezone(timedelta(hours=5, minutes=30))
        ).isoformat(),
        "duration_minutes": 45,
        "meeting_details": "Office, Room Blue",
    }


def _started(item):
    with _test_session() as db:
        db.get(JobInterview, uuid.UUID(item["id"])).starts_at = (
            utcnow_naive() - timedelta(minutes=50)
        )
        db.commit()


@pytest.fixture
def hiring(client):
    org, owner, admin, hr, employee = _setup_org_team(client)
    team = client.get(
        f"/api/v1/organizations/{org['id']}/members", headers=owner
    ).json()
    members = {m["role"]: m for m in team}
    job = _publish_job(client, org["id"], owner, hr)
    _, applicant = _register_and_login(client, "applicant@example.com")
    _create_candidate_profile(client, applicant)
    path = _apply(client, org, job, applicant)
    return org, owner, admin, hr, employee, members, job, applicant, path


def test_human_workflow_privacy_and_audit(client, hiring):
    org, owner, admin, hr, employee, members, job, applicant, path = hiring
    slot = _slot(members["hr"]["user_id"])
    assert client.post(f"{path}/interviews", headers=hr, json=slot).status_code == 409
    url = _shortlist(client, path, admin)
    panel = client.get(url, headers=hr).json()
    assert {i["role"] for i in panel["interviewers"]} == {"owner", "admin", "hr"}
    response = client.post(url, headers=owner, json=slot)
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["revision"] == 1 and item["starts_at"].endswith("Z")
    assert datetime.fromisoformat(item["starts_at"]) == datetime.fromisoformat(
        slot["starts_at"]
    )
    assert client.get(path, headers=hr).json()["assigned_to_me"]
    assert not client.get(path, headers=admin).json()["assigned_to_me"]
    assert (
        client.post(
            url, headers=admin, json={**slot, "expected_revision": 4}
        ).status_code
        == 409
    )
    action = f"{url}/{item['id']}"
    completion = {"expected_revision": 1, "scorecard": SCORECARD}
    assert (
        client.post(f"{action}/complete", headers=hr, json=completion).status_code
        == 409
    )
    changed = {
        **slot,
        "expected_revision": 1,
        "duration_minutes": 60,
        "meeting_details": "New room",
    }
    res = client.post(f"{action}/reschedule", headers=admin, json=changed)
    assert res.status_code == 200 and res.json()["revision"] == 2, res.text
    for suffix in ("cancel", "reschedule"):
        body = changed if suffix == "reschedule" else {"expected_revision": 1}
        assert (
            client.post(f"{action}/{suffix}", headers=owner, json=body).status_code
            == 409
        )
    mine = client.get(MINE, headers=applicant).json()["items"][0]
    assert mine["interviews"] == [
        {
            "status": "scheduled",
            "starts_at": item["starts_at"],
            "duration_minutes": 60,
            "meeting_details": "New room",
        }
    ]
    assert client.get(MINE, headers=employee).json()["items"] == []
    assert (
        client.post(
            f"{action}/cancel", headers=hr, json={"expected_revision": 2}
        ).json()["status"]
        == "cancelled"
    )
    assert (
        client.post(
            f"{action}/complete",
            headers=hr,
            json={**completion, "expected_revision": 3},
        ).status_code
        == 409
    )
    assert (
        client.post(url, headers=owner, json=slot).status_code == 409
    )  # replay after cancellation
    second = client.post(url, headers=hr, json={**slot, "expected_revision": 4}).json()
    _started(second)
    action = f"{url}/{second['id']}"
    assert (
        client.post(f"{action}/complete", headers=owner, json=completion).status_code
        == 403
    )
    for invalid in (
        {"role_skills": 0},
        {"problem_solving": 6},
        {"communication": True},
        {"communication_evidence": "   "},
        {"decision": "hire"},
    ):
        bad = {**completion, "scorecard": {**SCORECARD, **invalid}}
        assert (
            client.post(f"{action}/complete", headers=hr, json=bad).status_code == 422
        )
    saved = client.post(f"{action}/complete", headers=hr, json=completion)
    assert (
        saved.status_code == 200 and saved.json()["status"] == "completed"
    ), saved.text
    for suffix, body in [
        ("complete", completion),
        ("cancel", {}),
        ("reschedule", slot),
    ]:
        assert (
            client.post(
                f"{action}/{suffix}", headers=hr, json={**body, "expected_revision": 2}
            ).status_code
            == 409
        )
    history = client.get(url, headers=admin).json()["items"]
    assert history[0]["scorecard"] == SCORECARD and history[1]["scorecard"] is None
    mine = client.get(MINE, headers=applicant).json()["items"][0]
    assert mine["status"] == "shortlist_review"
    assert [i["status"] for i in mine["interviews"]] == ["completed", "cancelled"]
    for item in mine["interviews"]:
        assert set(item) == {
            "status",
            "starts_at",
            "duration_minutes",
            "meeting_details",
        }
    assert "scorecard" not in client.get(path, headers=owner).text
    assert (
        "Private observation"
        not in client.get(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}", headers=hr
        ).text
    )
    with _test_session() as db:
        logs = (
            db.query(AuditLog)
            .filter_by(target_type="job_interview")
            .order_by(AuditLog.created_at)
            .all()
        )
        assert [l.action.split(".")[1] for l in logs] == [
            "scheduled",
            "rescheduled",
            "cancelled",
            "scheduled",
            "completed",
        ]
        assert all(
            set(l.metadata_json) == {"application_id", "revision", "status"}
            for l in logs
        )


def test_validation_scope_reassignment_and_fresh_roles(client, hiring):
    org, owner, admin, hr, employee, members, _, applicant, path = hiring
    url = _shortlist(client, path, hr)
    slot = _slot(members["hr"]["user_id"])
    for invalid in (
        {"starts_at": "2031-01-01T10:00:00"},
        {"starts_at": "2020-01-01T00:00:00Z"},
        {"starts_at": 2222222222},
        {"duration_minutes": 14},
        {"duration_minutes": 181},
        {"duration_minutes": 45.5},
        {"status": "completed"},
        {"meeting_details": " "},
        {"expected_revision": True},
    ):
        assert (
            client.post(url, headers=owner, json={**slot, **invalid}).status_code == 422
        )
    other, outsider = _register_and_login(client, "other@example.com")
    org2 = _create_org(client, outsider, "Other")
    for headers, code in [
        (employee, 403),
        (applicant, 404),
        (outsider, 404),
        ({}, 401),
    ]:
        assert client.get(url, headers=headers).status_code == code
        assert client.post(url, headers=headers, json=slot).status_code == code
    assert (
        client.get(url.replace(org["id"], org2["id"]), headers=outsider).status_code
        == 404
    )
    for uid in [members["employee"]["user_id"], other["id"]]:
        assert (
            client.post(
                url, headers=hr, json={**slot, "interviewer_user_id": uid}
            ).status_code
            == 409
        )
    item = client.post(url, headers=owner, json=slot).json()
    action = f"{url}/{item['id']}"
    result = client.patch(
        f"/api/v1/organizations/{org['id']}/members/{members['hr']['id']}",
        headers=owner,
        json={"role": "employee"},
    )
    assert result.status_code == 200
    assert client.get(url, headers=hr).status_code == 403
    assert (
        client.post(
            f"{action}/complete",
            headers=hr,
            json={"expected_revision": 1, "scorecard": SCORECARD},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{action}/reschedule", headers=owner, json={**slot, "expected_revision": 1}
        ).status_code
        == 409
    )
    reassigned = _slot(members["admin"]["user_id"], revision=1)
    assert (
        client.post(f"{action}/reschedule", headers=owner, json=reassigned).status_code
        == 200
    )
    assert client.get(path, headers=admin).json()["assigned_to_me"]
    assert (
        client.post(
            f"{url}/{uuid.uuid4()}/cancel", headers=owner, json={"expected_revision": 2}
        ).status_code
        == 404
    )


def test_applicant_staff_cannot_manage_or_read_own_scorecard(client, hiring):
    org, owner, admin, hr, _, members, job, _, _ = hiring
    _create_candidate_profile(client, hr)
    path = _apply(client, org, job, hr)
    url = _shortlist(client, path, owner)
    assert (
        client.post(
            url, headers=owner, json=_slot(members["hr"]["user_id"])
        ).status_code
        == 409
    )
    assert (
        client.post(
            url, headers=hr, json=_slot(members["admin"]["user_id"])
        ).status_code
        == 403
    )
    item = client.post(
        url, headers=owner, json=_slot(members["admin"]["user_id"])
    ).json()
    _started(item)
    assert (
        client.post(
            f"{url}/{item['id']}/complete",
            headers=admin,
            json={"expected_revision": 1, "scorecard": SCORECARD},
        ).status_code
        == 200
    )
    assert client.get(url, headers=hr).status_code == 403
    assert client.get(path, headers=hr).json()["can_manage_interviews"] is False
    assert "Private observation" not in client.get(MINE, headers=hr).text
    assert (
        "Private observation"
        not in client.get(
            f"/api/v1/organizations/{org['id']}/audit-logs", headers=hr
        ).text
    )


def test_participant_conflicts_across_jobs_and_tenants(client, hiring):
    org, owner, _, hr, employee, members, job, applicant, path = hiring
    url = _shortlist(client, path, hr)
    slot = _slot(members["hr"]["user_id"])
    assert client.post(url, headers=hr, json=slot).status_code == 201
    _create_candidate_profile(client, employee)
    url2 = _shortlist(client, _apply(client, org, job, employee), owner)
    start = datetime.fromisoformat(slot["starts_at"])
    for offset in [-44, 0, 44]:
        overlap = _slot(slot["interviewer_user_id"], start + timedelta(minutes=offset))
        assert client.post(url2, headers=owner, json=overlap).status_code == 409
    adjacent = _slot(slot["interviewer_user_id"], start + timedelta(minutes=45))
    second = client.post(url2, headers=owner, json=adjacent).json()
    assert (
        client.post(
            f"{url2}/{second['id']}/reschedule",
            headers=owner,
            json={**slot, "expected_revision": 1},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{url}/{second['id']}/cancel", headers=owner, json={"expected_revision": 1}
        ).status_code
        == 404
    )
    org2 = _create_org(client, owner, "Other hiring team")
    job2 = _publish_job(client, org2["id"], owner, owner)
    url3 = _shortlist(client, _apply(client, org2, job2, applicant), owner)
    conflict = client.post(
        url3, headers=owner, json=_slot(members["owner"]["user_id"], start)
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "This time is unavailable. Choose another time."
    assert client.get(url3, headers=owner).json()["items"] == []


def test_account_cleanup_cancels_unlinks_and_erases(client, hiring):
    _, owner, _, hr, _, members, _, applicant, path = hiring
    url = _shortlist(client, path, hr)
    slot = _slot(members["hr"]["user_id"])
    item = client.post(url, headers=owner, json=slot).json()
    _started(item)
    assert (
        client.post(
            f"{url}/{item['id']}/complete",
            headers=hr,
            json={"expected_revision": 1, "scorecard": SCORECARD},
        ).status_code
        == 200
    )
    assert (
        client.post(
            url, headers=owner, json={**slot, "expected_revision": 4}
        ).status_code
        == 201
    )
    assert (
        client.post(DELETE, headers=hr, json={"password": "password123"}).status_code
        == 204
    )
    records = client.get(url, headers=owner).json()["items"]
    assert all(
        r["interviewer_user_id"] is None and r["interviewer_name"] is None
        for r in records
    )
    assert records[0]["status"] == "cancelled" and records[1]["scorecard"] == SCORECARD
    assert (
        client.post(
            DELETE, headers=applicant, json={"password": "password123"}
        ).status_code
        == 204
    )
    assert client.get(url, headers=owner).status_code == 404
    with _test_session() as db:
        assert (
            not db.query(JobInterview).count()
            and not db.query(InterviewScorecard).count()
        )


def test_solo_org_deletion_requires_confirmation_and_removes_history(client):
    user, owner = _register_and_login(client, "solo@example.com")
    org = _create_org(client, owner)
    job = _publish_job(client, org["id"], owner, owner)
    _, applicant = _register_and_login(client, "solo-applicant@example.com")
    _create_candidate_profile(client, applicant)
    url = _shortlist(client, _apply(client, org, job, applicant), owner)
    item = client.post(url, headers=owner, json=_slot(user["id"])).json()
    _started(item)
    assert (
        client.post(
            f"{url}/{item['id']}/complete",
            headers=owner,
            json={"expected_revision": 1, "scorecard": SCORECARD},
        ).status_code
        == 200
    )
    body = {"password": "password123"}
    assert client.post(DELETE, headers=owner, json=body).status_code == 409
    assert client.get(url, headers=owner).json()["items"][0]["scorecard"] == SCORECARD
    body["confirm_delete_organization_ids"] = [org["id"]]
    assert client.post(DELETE, headers=owner, json=body).status_code == 204
    with _test_session() as db:
        assert (
            not db.query(JobInterview).count()
            and not db.query(InterviewScorecard).count()
        )


def test_interview_migration_preserves_applications_and_enforces_tenants(tmp_path):
    url = f"sqlite:///{(tmp_path / 'interviews.db').as_posix()}"
    backend = Path(__file__).resolve().parents[1]

    def migrate(direction, target):
        subprocess.run(
            [sys.executable, "-m", "alembic", direction, target],
            cwd=backend,
            env={**os.environ, "DATABASE_URL": url},
            check=True,
        )

    migrate("upgrade", "d4e5f6a7b8c9")
    engine = create_engine(url)
    org, other, job, applicant, reviewer, application, interview = [
        uuid.uuid4() for _ in range(7)
    ]
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        for uid in (applicant, reviewer):
            conn.execute(
                User.__table__.insert().values(
                    id=uid,
                    email=f"{uid}@example.com",
                    password_hash="hash",
                    full_name="Test",
                )
            )
        for oid in (org, other):
            conn.execute(
                Organization.__table__.insert().values(
                    id=oid, slug=oid.hex, name="Test"
                )
            )
        conn.execute(
            OrganizationMembership.__table__.insert().values(
                organization_id=org, user_id=reviewer, role="hr"
            )
        )
        conn.execute(
            JobRequisition.__table__.insert().values(
                id=job,
                organization_id=org,
                slug="job",
                title="Role",
                location="Remote",
                description="Role description",
            )
        )
        conn.execute(
            JobApplication.__table__.insert().values(
                id=application,
                organization_id=org,
                job_requisition_id=job,
                applicant_user_id=applicant,
                applicant_full_name="Candidate",
                applicant_email="test@example.com",
            )
        )
    engine.dispose()
    migrate("upgrade", "head")
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        insert = JobInterview.__table__.insert().values(
            id=interview,
            organization_id=org,
            application_id=application,
            interviewer_user_id=reviewer,
            starts_at=utcnow_naive(),
            duration_minutes=45,
            meeting_details="Room A",
        )
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.execute(
                insert.values(
                    organization_id=other, status="cancelled", interviewer_user_id=None
                )
            )
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.execute(insert.values(interviewer_user_id=applicant))
        conn.execute(insert)
        with pytest.raises(IntegrityError, match="UNIQUE"):
            conn.execute(insert.values(id=uuid.uuid4()))
        card = InterviewScorecard.__table__.insert().values(
            interview_id=interview, **SCORECARD
        )
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.execute(card.values(organization_id=other))
        conn.execute(card.values(organization_id=org))
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()
    migrate("downgrade", "d4e5f6a7b8c9")
    assert not {"job_interviews", "interview_scorecards"}.intersection(
        inspect(engine).get_table_names()
    )
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT id FROM job_applications")).scalar_one()
            == application.hex
        )
    engine.dispose()
