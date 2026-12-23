"""Tests for Phase 5 Enterprise Governance: RBAC, retention policy, preview, redacted audit CSV/JSON export, and Alembic roundtrip."""

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sqlalchemy as sa
from app.routes.governance import _csv_safe
from tests.test_jobs import _setup_org_team


def test_csv_formula_injection_neutralized():
    assert _csv_safe("=CMD|' /C calc'!A0").startswith("'")
    assert _csv_safe("+1+1").startswith("'")
    assert _csv_safe("-2+3").startswith("'")
    assert _csv_safe("@SUM(A1)").startswith("'")
    assert _csv_safe("normal value") == "normal value"


def test_governance_rbac_retention_and_redacted_export(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    other_org = client.post(
        "/api/v1/organizations",
        headers=owner,
        json={"name": "Other Gov Co", "industry": "IT"},
    ).json()
    base = f"/api/v1/organizations/{org['id']}"
    gov = base + "/governance"

    # Employee and HR CANNOT access admin-only governance endpoints (403).
    for hdr in (worker, hr):
        assert client.get(gov + "/security-summary", headers=hdr).status_code == 403
        assert client.get(gov + "/retention", headers=hdr).status_code == 403
        assert (
            client.get(gov + "/audit-export?format=csv", headers=hdr).status_code == 403
        )

    # Owner/admin see posture snapshot & default retention policy.
    summary = client.get(gov + "/security-summary", headers=owner)
    assert summary.status_code == 200, summary.text
    assert summary.json()["retention_configured"] is False
    assert summary.json()["employees_active"] >= 4

    # Out-of-range retention days rejected (422).
    assert (
        client.put(
            gov + "/retention",
            headers=admin,
            json={
                "audit_log_days": 5,
                "meeting_transcript_days": 180,
                "grievance_closed_days": 730,
                "onboarding_completed_days": 365,
            },
        ).status_code
        == 422
    )

    # Valid retention update persists & creates audit log.
    upd = client.put(
        gov + "/retention",
        headers=admin,
        json={
            "audit_log_days": 180,
            "meeting_transcript_days": 90,
            "grievance_closed_days": 365,
            "onboarding_completed_days": 180,
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["policy"]["configured"] is True
    assert upd.json()["policy"]["audit_log_days"] == 180
    assert upd.json()["preview"]["audit_logs_eligible"] == 0

    # Dry-run preview works cleanly without deleting data.
    assert client.post(gov + "/retention/preview", headers=admin).status_code == 200

    # Schedule a private 1:1 between HR and employee, then verify admin's audit export REDACTS it!
    people = {
        p["name"]: p["id"]
        for p in client.get(base + "/meetings", headers=hr).json()["people"]
    }
    start = (datetime.now(timezone.utc) + timedelta(days=3)).replace(
        minute=0, second=0, microsecond=0
    )
    mtg = client.post(
        base + "/meetings",
        headers=hr,
        json={
            "title": "Confidential Check",
            "meeting_type": "one_on_one",
            "starts_at": start.isoformat().replace("+00:00", "Z"),
            "ends_at": (start + timedelta(minutes=30))
            .isoformat()
            .replace("+00:00", "Z"),
            "participant_ids": [people["Hannah HR"], people["Eli Employee"]],
        },
    )
    assert mtg.status_code == 201
    mid = mtg.json()["id"]

    j_exp = client.get(gov + "/audit-export?format=json&limit=200", headers=admin)
    assert j_exp.status_code == 200
    assert j_exp.headers["cache-control"] == "no-store"
    assert j_exp.headers["x-content-type-options"] == "nosniff"
    items = j_exp.json()["items"]
    assert any(
        i["action"] == "meeting.private_event" and i["metadata"] == {"restricted": True}
        for i in items
    )
    assert not any(i["target_id"] == mid for i in items)

    c_exp = client.get(gov + "/audit-export?format=csv&limit=200", headers=admin)
    assert c_exp.status_code == 200
    assert "text/csv" in c_exp.headers["content-type"]
    assert "meeting.private_event" in c_exp.text
    assert mid not in c_exp.text

    # Cross-tenant isolation: non-member cannot query other org.
    assert client.get(
        f"/api/v1/organizations/{other_org['id']}/governance/security-summary",
        headers=worker,
    ).status_code in (403, 404)


def test_governance_migration_roundtrip(tmp_path):
    db_path = tmp_path / "gov_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "bc69b0c1d2e3"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "cd70c1d2e3f4"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "bc69b0c1d2e3"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = sa.create_engine(url)
    assert "org_retention_policies" not in sa.inspect(engine).get_table_names()
    engine.dispose()


def test_automation_revocation(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    root = f"/api/v1/organizations/{org['id']}"
    url = root + "/governance/automation"
    plan = root + "/ai/actions/plan"
    instruction = {"instruction": "Invite synthetic@example.com as employee"}
    item = client.post(plan, json=instruction, headers=hr).json()
    settings = dict(
        revision=0,
        meeting_planning=False,
        transcript_processing=False,
        invite_planning=False,
    )
    for actor in (hr, worker):
        assert client.put(url, headers=actor, json=settings).status_code == 403
    assert client.put(url, headers=admin, json=settings).status_code == 200
    assert client.put(url, headers=owner, json=settings).status_code == 409
    assert client.post(plan, headers=hr, json=instruction).status_code == 403
    path = root + "/ai/actions/" + item["id"]
    assert client.get(path, headers=hr).status_code == 200
    response = client.post(
        path + "/confirm", headers=hr, json={"idempotency_key": "revocation-check"}
    )
    assert response.status_code == 403
    assert client.get(root + "/setup", headers=owner).json() == {"revision": 0}


def test_provider_check_permissions_and_redaction(client, monkeypatch):
    from types import SimpleNamespace

    from app.routes.governance import llm_service

    org, owner, admin, hr, worker = _setup_org_team(client)
    url = f"/api/v1/organizations/{org['id']}/governance/provider-check"
    monkeypatch.setattr(llm_service, "provider", "openai")
    monkeypatch.setattr(llm_service, "openai_client", None)
    assert client.post(url, headers=worker).status_code == 403
    assert client.post(url, headers=hr).status_code == 403
    assert client.post(url, headers=admin).status_code == 503

    async def lookup(model):
        exc = RuntimeError("secret-provider-context billing credits")
        exc.status_code = 429
        raise exc

    sdk = SimpleNamespace(models=SimpleNamespace(retrieve=lookup))
    sdk.with_options = lambda **kwargs: sdk
    monkeypatch.setattr(llm_service, "openai_client", sdk)
    r = client.post(url, headers=owner)
    assert r.status_code == 502
    assert "secret-provider-context" not in r.text
    assert "credits" in r.text
