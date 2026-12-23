"""Confidential HR grievances, anonymity guarantees, conflict-of-interest guards, and Alembic roundtrip."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from app.models.grievance import Grievance
from app.models.organization import AuditLog
from tests.test_applications import _test_session
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _invite_and_accept


def test_grievance_identified_anonymous_privacy_and_audit(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    other_org = client.post(
        "/api/v1/organizations",
        headers=owner,
        json={"name": "Second Tenant", "industry": "IT"},
    ).json()
    second_worker, _, _ = _invite_and_accept(
        client, owner, org["id"], "colleague@example.com", "Dana Peer", "employee"
    )
    root = f"/api/v1/organizations/{org['id']}/grievances"

    # 1. Employee submits an identified grievance.
    sub = client.post(
        root,
        headers=worker,
        json={
            "category": "workplace_safety",
            "severity": "high",
            "subject": "Broken stairwell lighting",
            "description": "The third-floor emergency stairwell lights have been flickering for two days.",
            "is_anonymous": False,
        },
    )
    assert sub.status_code == 201, sub.text
    case = sub.json()
    assert case["status"] == "submitted" and case["case_number"].startswith("GRV-")
    assert "internal_notes" not in case and "tracking_token" not in case

    # Colleague CANNOT view worker's grievance (404).
    assert client.get(f"{root}/{case['id']}", headers=second_worker).status_code == 404
    assert client.get(root, headers=second_worker).json()["items"] == []

    # Cross-tenant isolation (404).
    assert (
        client.get(
            f"/api/v1/organizations/{other_org['id']}/grievances/{case['id']}",
            headers=owner,
        ).status_code
        == 404
    )

    # Employee cannot triage (403).
    assert (
        client.patch(
            f"{root}/{case['id']}",
            headers=worker,
            json={"status": "under_review", "expected_revision": 1},
        ).status_code
        == 403
    )

    # HR sees case, adds internal note, assigns self, moves to under_review.
    hr_list = client.get(root, headers=hr).json()
    assert len(hr_list["items"]) == 1
    hr_id = next(p["id"] for p in hr_list["hr_staff"] if p["role"] == "hr")
    upd = client.patch(
        f"{root}/{case['id']}",
        headers=hr,
        json={
            "status": "under_review",
            "assigned_hr_user_id": hr_id,
            "internal_notes": "CONFIDENTIAL: Facilities vendor contacted.",
            "expected_revision": 1,
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["internal_notes"] == "CONFIDENTIAL: Facilities vendor contacted."
    assert upd.json()["revision"] == 2

    # Stale revision rejected (409).
    assert (
        client.patch(
            f"{root}/{case['id']}",
            headers=hr,
            json={"status": "resolved", "expected_revision": 1},
        ).status_code
        == 409
    )

    # Reporter sees status update & HR reply, NEVER internal_notes.
    rep = client.post(
        f"{root}/{case['id']}/messages",
        headers=hr,
        json={"body": "Facilities is scheduled to inspect tomorrow morning."},
    )
    assert rep.status_code == 201
    mine = client.get(f"{root}/{case['id']}", headers=worker).json()
    assert "internal_notes" not in mine
    assert len(mine["messages"]) == 1

    # 2. Employee submits a TRUE anonymous grievance.
    anon = client.post(
        root,
        headers=worker,
        json={
            "category": "ethics",
            "severity": "critical",
            "subject": "Anonymous procurement concern",
            "description": "Suspected undisclosed vendor relationship in Q4 renewal process.",
            "is_anonymous": True,
        },
    )
    assert anon.status_code == 201, anon.text
    anon_case = anon.json()
    token = anon_case["tracking_token"]
    assert anon_case["reporter_name"] == "Anonymous"
    assert len(token) >= 16

    # DB enforces reporter_user_id IS NULL for anonymous cases.
    with _test_session() as db:
        row = db.query(Grievance).filter_by(case_number=anon_case["case_number"]).one()
        assert row.reporter_user_id is None
        # Audit log MUST NOT contain subject, description, internal notes, or actor for anonymous submission.
        logs = db.query(AuditLog).filter_by(organization_id=row.organization_id).all()
        g_logs = [l for l in logs if (l.action or "").startswith("grievance.")]
        assert g_logs
        for log in g_logs:
            meta_str = str(log.metadata_json)
            assert (
                "stairwell" not in meta_str
                and "vendor" not in meta_str
                and "CONFIDENTIAL" not in meta_str
            )
        anon_sub_log = next(
            l
            for l in g_logs
            if l.action == "grievance.submitted"
            and l.target_id == anon_case["case_number"]
        )
        assert anon_sub_log.actor_user_id is None

    # Wrong token fails (404); valid token tracks and posts anonymous reply without actor_user_id.
    assert (
        client.post(
            root + "/track",
            headers=worker,
            json={
                "case_number": anon_case["case_number"],
                "tracking_token": "wrong" * 6,
            },
        ).status_code
        == 404
    )
    tracked = client.post(
        root + "/track",
        headers=worker,
        json={
            "case_number": anon_case["case_number"],
            "tracking_token": token,
            "reply": "Happy to provide invoice dates anonymously.",
        },
    )
    assert tracked.status_code == 200
    assert len(tracked.json()["messages"]) == 1
    with _test_session() as db:
        reply_log = (
            db.query(AuditLog)
            .filter_by(action="grievance.reply", target_id=anon_case["case_number"])
            .first()
        )
        assert reply_log is not None and reply_log.actor_user_id is None

    # 3. Conflict-of-interest guard: HR cannot triage their own identified grievance.
    hr_case = client.post(
        root,
        headers=hr,
        json={
            "category": "compensation",
            "severity": "medium",
            "subject": "Payroll adjustment question",
            "description": "Reviewing bonus calculation discrepancy for last quarter.",
            "is_anonymous": False,
        },
    ).json()
    assert (
        client.patch(
            f"{root}/{hr_case['id']}",
            headers=hr,
            json={"status": "under_review", "expected_revision": 1},
        ).status_code
        == 403
    )
    # Owner CAN triage HR's case.
    assert (
        client.patch(
            f"{root}/{hr_case['id']}",
            headers=owner,
            json={"status": "under_review", "expected_revision": 1},
        ).status_code
        == 200
    )

    # Activity inbox reports open grievance count for staff ONLY (never subject).
    inbox_owner = client.get(
        f"/api/v1/organizations/{org['id']}/activity", headers=owner
    ).json()["inbox"]
    assert any(item["page"] == "Grievances" for item in inbox_owner)
    assert "stairwell" not in str(inbox_owner) and "procurement" not in str(inbox_owner)
    inbox_emp = client.get(
        f"/api/v1/organizations/{org['id']}/activity", headers=second_worker
    ).json()["inbox"]
    assert not any(item["page"] == "Grievances" for item in inbox_emp)


def test_grievance_migration_roundtrip_and_anonymity_check(tmp_path):
    import os
    import subprocess
    import sys

    db_path = tmp_path / "grv_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "5c03b4c5d6e7"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "6d14c5d6e7f8"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = sa.create_engine(url)
    with engine.connect() as conn:
        conn.execute(sa.text("PRAGMA foreign_keys=ON"))
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                sa.text(
                    "INSERT INTO hr_grievances "
                    "(id, organization_id, case_number, category, severity, status, subject, description, "
                    "is_anonymous, reporter_user_id, revision, created_at, updated_at) "
                    "VALUES (:id, :org, 'GRV-TEST1234', 'ethics', 'low', 'submitted', 'Subj', 'Description text', "
                    "1, :uid, 1, '2030-01-01', '2030-01-01')"
                ),
                {"id": uuid4().hex, "org": uuid4().hex, "uid": uuid4().hex},
            )
    engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "5c03b4c5d6e7"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine2 = sa.create_engine(url)
    tables = sa.inspect(engine2).get_table_names()
    assert "hr_grievances" not in tables and "hr_grievance_messages" not in tables
    engine2.dispose()
