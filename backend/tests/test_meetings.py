import os
import subprocess
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from app.models import AuditLog, Meeting, MeetingParticipant
from app.models.meeting import utcnow_naive as model_utcnow
from app.routes import leave, meetings
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from tests.test_applications import (
    _create_candidate_profile,
    _publish_job,
    _test_session,
)
from tests.test_job_interviews import _apply, _shortlist, _slot
from tests.test_jobs import _setup_org_team
from tests.test_leave import POLICY, payload
from tests.test_organizations import (
    _create_org,
    _invite_and_accept,
    _register_and_login,
)


def _freeze(monkeypatch, instant=datetime(2030, 1, 1, 8, 0, 0)):
    monkeypatch.setattr(meetings, "utcnow_naive", lambda: instant)
    monkeypatch.setattr(leave, "today", lambda: instant.date())
    import app.models.meeting as meeting_model

    monkeypatch.setattr(meeting_model, "utcnow_naive", lambda: instant)


def _post(client, path, headers, body, expected_status):
    r = client.post(path, headers=headers, json=body)
    assert (
        r.status_code == expected_status
    ), f"{r.status_code} != {expected_status}: {r.text}"
    return r.json() if r.content else None


def test_meeting_lifecycle_conflicts_and_privacy(client, monkeypatch):
    _freeze(monkeypatch)
    org, owner, admin, hr, worker = _setup_org_team(client)
    # Add a second employee so we can verify participant privacy for non-participants.
    second_worker, _, _ = _invite_and_accept(
        client, owner, org["id"], "worker2@example.com", "Sam Second", "employee"
    )
    # Create an applicant and schedule a hiring interview with admin as interviewer.
    job = _publish_job(client, org["id"], owner, hr)
    _, applicant = _register_and_login(client, "cand@example.com", "Pat Candidate")
    _create_candidate_profile(client, applicant)
    app_path = _apply(client, org, job, applicant)
    interview_path = _shortlist(client, app_path, hr)
    members = {
        m["role"]: m
        for m in client.get(
            f"/api/v1/organizations/{org['id']}/members", headers=owner
        ).json()
    }
    admin_user_id = members["admin"]["user_id"]
    _post(
        client,
        interview_path,
        hr,
        _slot(admin_user_id, start=datetime(2030, 1, 3, 14, 0, tzinfo=timezone.utc)),
        201,
    )

    base = f"/api/v1/organizations/{org['id']}"
    root = base + "/meetings"
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli = people["Eli Employee"]
    sam = people["Sam Second"]
    olivia = people["Olivia Owner"]
    adam = people["Adam Admin"]
    holly = people["Hannah HR"]

    # Non-staff cannot create or check availability.
    body = {
        "title": "Confidential Performance Check-in",
        "meeting_type": "performance_review",
        "starts_at": "2030-01-03T10:00:00Z",
        "ends_at": "2030-01-03T11:00:00Z",
        "participant_ids": [holly, eli],
        "location_or_link": "https://meet.example.com/private-room",
        "agenda": "Discuss confidential Q4 compensation band.",
    }
    _post(client, root, worker, body, 403)
    _post(
        client,
        root + "/availability",
        worker,
        {
            "participant_ids": [eli],
            "starts_at": body["starts_at"],
            "ends_at": body["ends_at"],
        },
        403,
    )

    # Cross-tenant isolation.
    other = _create_org(client, owner, "Second Company")
    _post(client, f"/api/v1/organizations/{other['id']}/meetings", owner, body, 404)

    # Input validation: naive datetime, bad link scheme, short duration, blank title.
    _post(client, root, hr, dict(body, starts_at="2030-01-03T10:00:00"), 422)
    _post(client, root, hr, dict(body, location_or_link="javascript:alert(1)"), 422)
    _post(
        client,
        root,
        hr,
        dict(body, location_or_link="ftp://files.example.com/room"),
        422,
    )
    _post(client, root, hr, dict(body, ends_at="2030-01-03T10:10:00Z"), 422)
    _post(client, root, hr, dict(body, ends_at="2030-01-03T19:00:00Z"), 422)
    _post(client, root, hr, dict(body, title="   "), 422)
    _post(
        client,
        root,
        hr,
        dict(body, starts_at="2029-12-31T10:00:00Z", ends_at="2029-12-31T11:00:00Z"),
        422,
    )

    # Create private meeting with duplicate participant IDs (should deduplicate cleanly).
    created = _post(
        client, root, hr, dict(body, participant_ids=[holly, eli, eli]), 201
    )
    assert len(created["participants"]) == 2
    assert created["private"] is True
    assert created["revision"] == 1
    meeting_url = f"{root}/{created['id']}"

    # Adjacent half-open meeting is allowed for Eli.
    adj = _post(
        client,
        root,
        hr,
        {
            "title": "Onboarding Welcome",
            "meeting_type": "induction",
            "starts_at": "2030-01-03T11:00:00Z",
            "ends_at": "2030-01-03T11:30:00Z",
            "participant_ids": [eli, sam],
        },
        201,
    )

    # Participant privacy:
    # - Eli sees both meetings they attend, and cannot see people list.
    eli_view = client.get(root, headers=worker).json()
    assert eli_view["staff"] is False and eli_view["people"] == []
    assert {m["id"] for m in eli_view["items"]} == {created["id"], adj["id"]}
    # - Sam sees ONLY adj (not the private meeting with Eli).
    sam_view = client.get(root, headers=second_worker).json()
    assert {m["id"] for m in sam_view["items"]} == {adj["id"]}
    assert client.get(meeting_url, headers=second_worker).status_code == 404
    # - Admin (non-organizer staff) CANNOT see or manage HR's private performance review.
    admin_view = client.get(root, headers=admin).json()
    assert {m["id"] for m in admin_view["items"]} == {adj["id"]}
    assert client.get(meeting_url, headers=admin).status_code == 404
    _post(client, meeting_url + "/cancel", admin, {"expected_revision": 1}, 404)
    _post(
        client,
        meeting_url + "/reschedule",
        admin,
        dict(
            body,
            expected_revision=1,
            starts_at="2030-01-03T12:00:00Z",
            ends_at="2030-01-03T12:30:00Z",
        ),
        404,
    )

    # Availability check reports busy WITHOUT leaking title/agenda/link/reason.
    avail = _post(
        client,
        root + "/availability",
        admin,
        {
            "participant_ids": [eli, sam],
            "starts_at": "2030-01-03T10:15:00Z",
            "ends_at": "2030-01-03T10:45:00Z",
            # Attempting to bypass privacy via exclude_meeting_id on HR's private meeting fails.
            "exclude_meeting_id": created["id"],
        },
        200,
    )
    assert avail["available"] is False
    assert avail["busy"] == [{"id": eli, "name": "Eli Employee"}]
    avail_text = str(avail).lower()
    assert (
        "confidential" not in avail_text
        and "compensation" not in avail_text
        and "meet.example" not in avail_text
    )

    # Booking conflict against hiring interview does not leak candidate name.
    interview_conflict = client.post(
        root,
        headers=hr,
        json={
            "title": "Team Sync",
            "meeting_type": "team_meeting",
            "starts_at": "2030-01-03T14:15:00Z",
            "ends_at": "2030-01-03T14:45:00Z",
            "participant_ids": [adam, olivia],
        },
    )
    assert interview_conflict.status_code == 409
    assert (
        "Pat Candidate" not in interview_conflict.text
        and "Adam Admin" in interview_conflict.text
    )

    # Overlapping booking rejected (409).
    _post(client, root, hr, dict(body, title="Overlap attempt"), 409)

    # Reschedule with optimistic locking + stale revision conflict.
    rescheduled = _post(
        client,
        meeting_url + "/reschedule",
        hr,
        dict(
            body,
            expected_revision=1,
            starts_at="2030-01-04T09:00:00Z",
            ends_at="2030-01-04T10:00:00Z",
        ),
        200,
    )
    assert rescheduled["revision"] == 2
    _post(client, meeting_url + "/cancel", hr, {"expected_revision": 1}, 409)

    # Leave approval is blocked by Eli's overlapping meeting on 2030-01-04.
    _post(client, base + "/leave/policy", owner, POLICY, 200)
    plan = _post(
        client, base + "/leave/preview", worker, {"prompt": "leave 2030-01-04"}, 200
    )
    req = _post(client, base + "/leave/requests", worker, payload(plan), 200)
    approve = f"{base}/leave/requests/{req['id']}/approve"
    _post(client, approve, hr, {}, 409)

    # Cancel meeting -> frees leave approval AND slot availability.
    cancelled = _post(
        client, meeting_url + "/cancel", hr, {"expected_revision": 2}, 200
    )
    assert cancelled["cancelled"] is True and cancelled["revision"] == 3
    _post(client, approve, hr, {}, 200)

    # Meeting booking now blocked by approved leave on 2030-01-04.
    _post(
        client,
        root,
        hr,
        dict(
            body,
            title="Post-leave check",
            starts_at="2030-01-04T11:00:00Z",
            ends_at="2030-01-04T12:00:00Z",
        ),
        409,
    )

    # Verify audit logs never leak title, agenda, or meeting link.
    with _test_session() as db:
        audits = db.query(AuditLog).filter(AuditLog.action.like("meeting.%")).all()
        assert len(audits) == 4  # created, adj created, rescheduled, cancelled
        for entry in audits:
            blob = str(entry.metadata_json or "").lower()
            assert "confidential" not in blob
            assert "compensation" not in blob
            assert "meet.example" not in blob


def test_meeting_cleanup_on_deactivation_and_solo_org_delete(client, monkeypatch):
    _freeze(monkeypatch)
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}"
    root = base + "/meetings"
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli, adam, holly = people["Eli Employee"], people["Adam Admin"], people["Hannah HR"]

    # 1:1 meeting with Eli (should cancel when Eli is deactivated).
    one_on_one = _post(
        client,
        root,
        hr,
        {
            "title": "Eli 1:1",
            "meeting_type": "one_on_one",
            "starts_at": "2030-01-05T10:00:00Z",
            "ends_at": "2030-01-05T10:30:00Z",
            "participant_ids": [holly, eli],
        },
        201,
    )
    # Team meeting with 3 people (should remain active with 2 people and bumped revision).
    team = _post(
        client,
        root,
        hr,
        {
            "title": "Ops Sync",
            "meeting_type": "team_meeting",
            "starts_at": "2030-01-05T12:00:00Z",
            "ends_at": "2030-01-05T12:30:00Z",
            "participant_ids": [holly, adam, eli],
        },
        201,
    )

    resp = client.patch(
        f"{base}/employees/{eli}", headers=owner, json={"status": "inactive"}
    )
    assert resp.status_code == 200, resp.text

    items = {m["id"]: m for m in client.get(root, headers=hr).json()["items"]}
    assert items[one_on_one["id"]]["cancelled"] is True
    assert items[team["id"]]["cancelled"] is False
    assert items[team["id"]]["revision"] == 2
    assert {p["id"] for p in items[team["id"]]["participants"]} == {holly, adam}

    # Solo org deletion cleans up meetings cleanly.
    _, solo_headers = _register_and_login(client, "solo@example.com", "Solo Owner")
    solo_org = _create_org(client, solo_headers, "Solo Org")
    solo_people = client.get(
        f"/api/v1/organizations/{solo_org['id']}/meetings", headers=solo_headers
    ).json()["people"]
    _post(
        client,
        f"/api/v1/organizations/{solo_org['id']}/meetings",
        solo_headers,
        {
            "title": "Solo Planning",
            "meeting_type": "hr_meeting",
            "starts_at": "2030-01-06T10:00:00Z",
            "ends_at": "2030-01-06T10:30:00Z",
            "participant_ids": [solo_people[0]["id"]],
        },
        201,
    )
    del_resp = client.post(
        "/api/v1/workspace/delete-account",
        headers=solo_headers,
        json={
            "password": "password123",
            "confirm_delete_organization_ids": [solo_org["id"]],
        },
    )
    assert del_resp.status_code == 204, del_resp.text
    with _test_session() as db:
        assert (
            db.query(Meeting)
            .filter_by(organization_id=uuid.UUID(solo_org["id"]))
            .count()
            == 0
        )
        assert (
            db.query(MeetingParticipant)
            .filter_by(organization_id=uuid.UUID(solo_org["id"]))
            .count()
            == 0
        )


def test_meeting_migration_roundtrip(tmp_path):
    db_file = tmp_path / "meeting_mig.db"
    db_url = f"sqlite:///{db_file}"
    env = dict(os.environ, DATABASE_URL=db_url)
    backend_dir = Path(__file__).resolve().parents[1]

    def _alembic(*args):
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend_dir,
            env=env,
            check=True,
        )

    _alembic("upgrade", "3ae1f2a3b4c5")
    _alembic("upgrade", "4bf2a3b4c5d6")

    engine = create_engine(db_url)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    insp = inspect(engine)
    assert "hr_meetings" in insp.get_table_names()
    assert "hr_meeting_participants" in insp.get_table_names()

    now = model_utcnow().isoformat(" ")
    org_a, org_b = uuid.uuid4().hex, uuid.uuid4().hex
    user_a, user_b = uuid.uuid4().hex, uuid.uuid4().hex
    mem_a, mem_b = uuid.uuid4().hex, uuid.uuid4().hex
    emp_a, emp_b = uuid.uuid4().hex, uuid.uuid4().hex
    meeting_a = uuid.uuid4().hex
    with engine.begin() as conn:
        for uid, email in [(user_a, "a@test.io"), (user_b, "b@test.io")]:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, full_name, password_hash, role, is_active, is_verified, token_version, created_at, updated_at) "
                    "VALUES (:id, :email, 'Test', 'x', 'CANDIDATE', 1, 1, 0, :t, :t)"
                ),
                {"id": uid, "email": email, "t": now},
            )
        for oid, slug, uid in [(org_a, "org-a", user_a), (org_b, "org-b", user_b)]:
            conn.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, created_by_user_id, is_active, created_at, updated_at) "
                    "VALUES (:id, :slug, :slug, :uid, 1, :t, :t)"
                ),
                {"id": oid, "slug": slug, "uid": uid, "t": now},
            )
        for mid, oid, uid in [(mem_a, org_a, user_a), (mem_b, org_b, user_b)]:
            conn.execute(
                text(
                    "INSERT INTO organization_memberships (id, organization_id, user_id, role, status, created_at, updated_at) "
                    "VALUES (:id, :oid, :uid, 'owner', 'active', :t, :t)"
                ),
                {"id": mid, "oid": oid, "uid": uid, "t": now},
            )
        for eid, oid, mid, uid in [
            (emp_a, org_a, mem_a, user_a),
            (emp_b, org_b, mem_b, user_b),
        ]:
            conn.execute(
                text(
                    "INSERT INTO employees (id, organization_id, membership_id, user_id, full_name, email, status, created_at, updated_at) "
                    "VALUES (:id, :oid, :mid, :uid, 'Emp', 'e@test.io', 'active', :t, :t)"
                ),
                {"id": eid, "oid": oid, "mid": mid, "uid": uid, "t": now},
            )
        conn.execute(
            text(
                "INSERT INTO hr_meetings (id, organization_id, organizer_employee_id, title, meeting_type, starts_at, ends_at, revision, created_at, updated_at) "
                "VALUES (:id, :oid, :eid, 'Sync', 'hr_meeting', '2030-01-03 10:00:00', '2030-01-03 11:00:00', 1, :t, :t)"
            ),
            {"id": meeting_a, "oid": org_a, "eid": emp_a, "t": now},
        )
        # Valid same-tenant participant succeeds.
        conn.execute(
            text(
                "INSERT INTO hr_meeting_participants (meeting_id, employee_id, organization_id) "
                "VALUES (:mid, :eid, :oid)"
            ),
            {"mid": meeting_a, "eid": emp_a, "oid": org_a},
        )

    # Cross-tenant participant FK must fail.
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO hr_meeting_participants (meeting_id, employee_id, organization_id) "
                    "VALUES (:mid, :eid, :oid)"
                ),
                {"mid": meeting_a, "eid": emp_b, "oid": org_a},
            )

    engine.dispose()
    _alembic("downgrade", "3ae1f2a3b4c5")
    engine2 = create_engine(db_url)
    tables = inspect(engine2).get_table_names()
    assert "hr_meetings" not in tables and "hr_meeting_participants" not in tables
    engine2.dispose()


def test_meeting_reminders_transcript_minutes_actions_ai_and_providers(
    client, monkeypatch
):
    _freeze(monkeypatch)
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}"
    root = base + "/meetings"
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli, holly = people["Eli Employee"], people["Hannah HR"]

    # Schedule a meeting with reminders (15m and 60m before).
    created = _post(
        client,
        root,
        hr,
        {
            "title": "Quarterly Check-in",
            "meeting_type": "one_on_one",
            "starts_at": "2030-01-03T10:00:00Z",
            "ends_at": "2030-01-03T11:00:00Z",
            "participant_ids": [holly, eli],
            "reminder_minutes": [15, 60],
        },
        201,
    )
    mid = created["id"]
    assert created["reminder_minutes"] == [15, 60]

    # Reminders list shows both reminders for Eli.
    eli_rems = client.get(root + "/reminders", headers=worker).json()["items"]
    assert len(eli_rems) == 2
    assert {r["minutes_before"] for r in eli_rems} == {15, 60}
    # Dismiss one reminder.
    _post(client, f"{root}/reminders/{eli_rems[0]['id']}/dismiss", worker, {}, 200)
    assert len(client.get(root + "/reminders", headers=worker).json()["items"]) == 1

    # Consent-gated transcript: missing/false consent MUST fail with 422.
    bad_tr = client.put(
        f"{root}/{mid}/transcript",
        headers=hr,
        json={
            "consent_confirmed": False,
            "consent_note": "none",
            "transcript_text": "Hello world transcript text.",
        },
    )
    assert bad_tr.status_code == 422
    # Admin cannot save transcript for HR's private 1:1 (404).
    forbidden_tr = client.put(
        f"{root}/{mid}/transcript",
        headers=admin,
        json={
            "consent_confirmed": True,
            "consent_note": "Verbal OK",
            "transcript_text": "Hello world transcript text.",
        },
    )
    assert forbidden_tr.status_code == 404
    # HR saves consented transcript.
    ok_tr = client.put(
        f"{root}/{mid}/transcript",
        headers=hr,
        json={
            "consent_confirmed": True,
            "consent_note": "Verbal consent recorded at start of meeting",
            "transcript_text": "Hannah: Q1 goals are onboarding speed. Eli: I will update the checklist by Friday.",
        },
    )
    assert ok_tr.status_code == 200

    # AI minutes generation returns honest 503 when LLM API key is missing.
    from app.services import meeting_ai

    monkeypatch.setattr(meeting_ai.llm_service, "is_configured", lambda: False)
    monkeypatch.setattr(
        meeting_ai.llm_service, "missing_config_vars", lambda: ["OPENAI_API_KEY"]
    )
    assert (
        client.post(f"{root}/{mid}/minutes/generate", headers=hr, json={}).status_code
        == 403
    )
    controls = {
        "revision": 0,
        "meeting_planning": True,
        "transcript_processing": True,
        "invite_planning": True,
    }
    assert (
        client.put(
            base + "/governance/automation", headers=admin, json=controls
        ).status_code
        == 200
    )
    unconf = client.post(f"{root}/{mid}/minutes/generate", headers=hr, json={})
    assert unconf.status_code == 503
    assert "OPENAI_API_KEY" in unconf.text

    # AI meeting coordinator falls back transparently to local parser with real availability check.
    ai_plan = _post(
        client,
        root + "/ai/plan",
        hr,
        {
            "instruction": 'Schedule a 1:1 "Follow-up" with Eli Employee 2030-01-03 10:15 for 30 minutes'
        },
        200,
    )
    assert ai_plan["mode"] == "local_parser"
    assert ai_plan["ai_configured"] is False
    assert ai_plan["availability"]["available"] is False
    assert ai_plan["availability"]["busy"][0]["name"] == "Eli Employee"

    # Mocked live LLM minutes generation extracts summary + action item.
    async def _fake_complete_json(system_prompt, user_prompt, max_tokens=1200):
        return {
            "summary": "Reviewed Q1 onboarding velocity goals.",
            "decisions": "- Standardize onboarding checklist.",
            "action_items": [
                {
                    "title": "Update onboarding checklist",
                    "assignee_employee_id": eli,
                    "due_date": "2030-01-10",
                }
            ],
        }

    monkeypatch.setattr(meeting_ai.llm_service, "is_configured", lambda: True)
    monkeypatch.setattr(meeting_ai.llm_service, "missing_config_vars", lambda: [])
    monkeypatch.setattr(meeting_ai.llm_service, "complete_json", _fake_complete_json)
    gen = _post(client, f"{root}/{mid}/minutes/generate", hr, {}, 200)
    assert gen["generated_by"] == "ai" and gen["action_items_created"] == 1

    # Assignee can update task status, NOT title.
    collab = client.get(f"{root}/{mid}/collab", headers=worker).json()
    task = collab["action_items"][0]
    assert (
        client.patch(
            f"{root}/{mid}/action-items/{task['id']}",
            headers=worker,
            json={"title": "Tampered", "expected_revision": task["revision"]},
        ).status_code
        == 403
    )
    updated = client.patch(
        f"{root}/{mid}/action-items/{task['id']}",
        headers=worker,
        json={"status": "completed", "expected_revision": task["revision"]},
    )
    assert updated.status_code == 200 and updated.json()["status"] == "completed"

    # Official external providers endpoint lists all 5 providers honestly.
    provs = client.get(root + "/providers", headers=hr).json()["providers"]
    assert {p["id"] for p in provs} == {
        "google_calendar",
        "google_meet",
        "outlook",
        "microsoft_teams",
        "zoom",
    }
    for p in provs:
        assert p["configured"] is False
        assert "MEETING_TOKEN_ENCRYPTION_KEY" in p["missing_env"]
    assert (
        client.post(f"{root}/providers/zoom/connect", headers=hr, json={}).status_code
        == 503
    )
