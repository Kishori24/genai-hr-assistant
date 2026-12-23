"""Security & data-integrity regression tests addressing the Astra Medium architecture review."""

import io
import os
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import sqlalchemy as sa
from app.models.meeting import Meeting, MeetingActionItem, MeetingTranscript
from app.models.organization import AuditLog, Employee
from app.models.reporting import ReportingLine
from app.routes.organizations import _record_audit
from app.routes.vault import _vault_root
from tests.test_applications import _test_session
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _invite_and_accept


def test_security_hardening_migration_roundtrip(tmp_path):
    db_path = tmp_path / "sec_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "ab58a9b0c1d2"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "bc69b0c1d2e3"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = sa.create_engine(url)
    insp = sa.inspect(engine)
    fks = insp.get_foreign_keys("hr_meeting_action_items")
    assignee_fk = next(
        fk for fk in fks if fk.get("name") == "fk_hr_meeting_actions_assignee"
    )
    assert (assignee_fk.get("options") or {}).get("ondelete", "").upper() == "RESTRICT"
    cols = {c["name"]: c for c in insp.get_columns("hr_meeting_transcripts")}
    assert str(cols["consent_confirmed"]["default"]).lower() in ("0", "false")
    engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "ab58a9b0c1d2"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        check=True,
    )


def test_recursive_audit_sanitization(client):
    org, owner, _, _, _ = _setup_org_team(client)
    import uuid

    org_uuid = uuid.UUID(org["id"])
    with _test_session() as db:
        entry = _record_audit(
            db,
            org_uuid,
            None,
            "test.nested_sanitize",
            "system",
            "1",
            {
                "ok": True,
                "nested": {
                    "access_token": "secret-val",
                    "api_key": "k-123",
                    "safe": "yes",
                },
                "items": [{"password": "pw", "label": "row1"}],
            },
        )
        db.commit()
        meta = entry.metadata_json
    assert meta["ok"] is True
    assert meta["nested"] == {"safe": "yes"}
    assert meta["items"] == [{"label": "row1"}]


def test_private_meeting_audit_redaction_and_audience_lock(client, monkeypatch):
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}"
    root = base + "/meetings"
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli, holly, adam = people["Eli Employee"], people["Hannah HR"], people["Adam Admin"]

    start = (datetime.now(timezone.utc) + timedelta(days=5)).replace(
        minute=0, second=0, microsecond=0
    )
    end = start + timedelta(minutes=30)
    mtg = client.post(
        root,
        headers=hr,
        json={
            "title": "Private Performance Check",
            "meeting_type": "one_on_one",
            "starts_at": start.isoformat().replace("+00:00", "Z"),
            "ends_at": end.isoformat().replace("+00:00", "Z"),
            "participant_ids": [holly, eli],
        },
    )
    assert mtg.status_code == 201, mtg.text
    mid = mtg.json()["id"]

    # Non-participating admin sees redacted private audit event.
    admin_logs = client.get(f"{base}/audit-logs?limit=100", headers=admin).json()
    redacted = [l for l in admin_logs if l["action"] == "meeting.private_event"]
    assert (
        redacted
        and redacted[0]["target_id"] is None
        and redacted[0]["metadata_json"] == {"restricted": True}
    )

    # Participating HR still sees the unredacted meeting event.
    hr_logs = client.get(f"{base}/audit-logs?limit=100", headers=hr).json()
    assert any(
        l["target_id"] == mid and l["action"] == "meeting.scheduled" for l in hr_logs
    )

    # Assigning action item to non-participant (Adam) is rejected (422).
    bad_ai = client.post(
        f"{root}/{mid}/action-items",
        headers=hr,
        json={"title": "Follow up", "assignee_employee_id": adam},
    )
    assert bad_ai.status_code == 422

    # Save consented transcript -> audience expansion & privacy downgrade rejected (409).
    tr = client.put(
        f"{root}/{mid}/transcript",
        headers=hr,
        json={
            "consent_confirmed": True,
            "consent_note": "Both participants verbally consented.",
            "transcript_text": "We agreed to finalize the Q1 growth plan by Friday.",
        },
    )
    assert tr.status_code == 200, tr.text

    # Adding Adam (new participant) -> 409.
    assert (
        client.post(
            f"{root}/{mid}/reschedule",
            headers=hr,
            json={
                "title": "Private Performance Check",
                "meeting_type": "one_on_one",
                "starts_at": (start + timedelta(hours=2))
                .isoformat()
                .replace("+00:00", "Z"),
                "ends_at": (end + timedelta(hours=2))
                .isoformat()
                .replace("+00:00", "Z"),
                "participant_ids": [holly, eli, adam],
                "expected_revision": 1,
            },
        ).status_code
        == 409
    )

    # Reclassifying private one_on_one -> team_meeting -> 409.
    assert (
        client.post(
            f"{root}/{mid}/reschedule",
            headers=hr,
            json={
                "title": "Private Performance Check",
                "meeting_type": "team_meeting",
                "starts_at": (start + timedelta(hours=2))
                .isoformat()
                .replace("+00:00", "Z"),
                "ends_at": (end + timedelta(hours=2))
                .isoformat()
                .replace("+00:00", "Z"),
                "participant_ids": [holly, eli],
                "expected_revision": 1,
            },
        ).status_code
        == 409
    )

    # Manual minutes are protected from silent AI overwrite.
    assert (
        client.put(
            f"{root}/{mid}/minutes",
            headers=hr,
            json={
                "summary": "Human written summary notes.",
                "decisions": "Approved training.",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(f"{root}/{mid}/minutes/generate", headers=hr, json={}).status_code
        == 409
    )


def test_onboarding_manager_rbac_and_audit(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    mgr_headers, _, _ = _invite_and_accept(
        client, owner, org["id"], "mgr@example.com", "Morgan Manager", "employee"
    )
    base = f"/api/v1/organizations/{org['id']}"
    people = {
        p["name"]: p["id"]
        for p in client.get(f"{base}/onboarding", headers=hr).json()["people"]
    }
    eli, morgan = people["Eli Employee"], people["Morgan Manager"]

    # Wire Eli -> reports to Morgan (non-staff manager).
    assert (
        client.post(
            f"{base}/reporting/{eli}",
            headers=hr,
            json={"manager_id": morgan, "expected_manager_id": None},
        ).status_code
        == 200
    )

    plan = client.post(
        f"{base}/onboarding",
        headers=hr,
        json={"employee_id": eli, "title": "Eli Onboarding", "include_defaults": True},
    ).json()
    mgr_task = next(t for t in plan["tasks"] if t["owner_role"] == "manager")
    hr_task = next(t for t in plan["tasks"] if t["owner_role"] == "hr")
    emp_task = next(t for t in plan["tasks"] if t["owner_role"] == "employee")

    # Morgan sees Eli's plan with is_manager=True.
    mgr_list = client.get(f"{base}/onboarding", headers=mgr_headers).json()["items"]
    assert any(p["id"] == plan["id"] and p["is_manager"] is True for p in mgr_list)

    # Morgan CAN update manager-owned task, CANNOT update hr-owned or employee-owned tasks.
    assert (
        client.patch(
            f"{base}/onboarding/{plan['id']}/tasks/{mgr_task['id']}",
            headers=mgr_headers,
            json={"status": "completed", "expected_revision": 1},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"{base}/onboarding/{plan['id']}/tasks/{hr_task['id']}",
            headers=mgr_headers,
            json={"status": "completed", "expected_revision": 1},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{base}/onboarding/{plan['id']}/tasks/{emp_task['id']}",
            headers=mgr_headers,
            json={"status": "completed", "expected_revision": 1},
        ).status_code
        == 403
    )

    # Adding a custom task emits onboarding.task_added audit entry.
    assert (
        client.post(
            f"{base}/onboarding/{plan['id']}/tasks",
            headers=hr,
            json={"title": "Book architecture walkthrough", "owner_role": "manager"},
        ).status_code
        == 201
    )
    audits = client.get(f"{base}/audit-logs?limit=50", headers=hr).json()
    assert any(a["action"] == "onboarding.task_added" for a in audits)


def test_vault_strict_validation_and_stream_download(client, tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUMENT_VAULT_DIR", str(tmp_path / "vault"))
    org, owner, admin, hr, worker = _setup_org_team(client)
    root = f"/api/v1/organizations/{org['id']}/documents"

    # Generic ZIP masquerading as DOCX is rejected (415).
    fake_zip = io.BytesIO()
    with zipfile.ZipFile(fake_zip, "w") as zf:
        zf.writestr("hello.txt", "not a docx")
    assert (
        client.post(
            root,
            headers=hr,
            data={
                "title": "Fake Docx",
                "category": "policy",
                "visibility": "all_employees",
            },
            files={
                "file": ("fake.docx", fake_zip.getvalue(), "application/octet-stream")
            },
        ).status_code
        == 415
    )

    # Invalid UTF-8 masquerading as TXT is rejected (415).
    assert (
        client.post(
            root,
            headers=hr,
            data={
                "title": "Bad Txt",
                "category": "policy",
                "visibility": "all_employees",
            },
            files={"file": ("bad.txt", b"\xff\xfe\xfa\xfb", "text/plain")},
        ).status_code
        == 415
    )

    # Real DOCX passes validation and streams back with matching SHA-256 header.
    real_docx = io.BytesIO()
    with zipfile.ZipFile(real_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    up = client.post(
        root,
        headers=hr,
        data={
            "title": "Real Policy",
            "category": "policy",
            "visibility": "all_employees",
        },
        files={
            "file": ("policy.docx", real_docx.getvalue(), "application/octet-stream")
        },
    )
    assert up.status_code == 201, up.text
    doc = up.json()
    dl = client.get(f"{root}/{doc['id']}/download", headers=worker)
    assert dl.status_code == 200
    assert dl.headers["x-document-sha256"] == doc["sha256_hash"]
    assert dl.content == real_docx.getvalue()


def test_recurring_shift_range_and_dst_gap(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}/shifts"
    people = {p["name"]: p["id"] for p in client.get(base, headers=hr).json()["people"]}
    eli = people["Eli Employee"]

    # Create America/New_York template at 02:30 local (nonexistent during spring-forward 2030-03-10!).
    tpl = client.post(
        base + "/templates",
        headers=hr,
        json={
            "title": "NY Night Handover",
            "employee_id": eli,
            "timezone_name": "America/New_York",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "start_minute": 150,
            "duration_minutes": 60,
        },
    )
    assert tpl.status_code == 201, tpl.text
    tid = tpl.json()["id"]

    # 63 inclusive calendar days rejected (422).
    assert (
        client.post(
            f"{base}/templates/{tid}/generate",
            headers=hr,
            json={"start_date": "2030-03-01", "end_date": "2030-05-02"},
        ).status_code
        == 422
    )

    # Spring-forward weekend (Mar 9–11, 2030): Mar 10 02:30 NY does not exist -> skipped cleanly!
    gen = client.post(
        f"{base}/templates/{tid}/generate",
        headers=hr,
        json={"start_date": "2030-03-09", "end_date": "2030-03-11"},
    )
    assert gen.status_code == 200, gen.text
    assert gen.json() == {"created": 2, "skipped": 1}
