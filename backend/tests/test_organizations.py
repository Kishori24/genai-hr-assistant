import os
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta

from app.main import app
from app.models.organization import (
    AIActionPlan,
    AuditLog,
    Employee,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    utcnow_naive,
)
from app.models.user import User
from database import Base, get_db
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker


@contextmanager
def _test_session():
    gen = app.dependency_overrides[get_db]()
    db = next(gen)
    try:
        yield db
    finally:
        gen.close()


def _register_and_login(
    client,
    email: str,
    full_name: str = "Test User",
    password: str = "password123",
    role: str = "candidate",
):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": full_name,
            "password": password,
            "role": role,
        },
    )
    assert reg.status_code == 201, reg.text
    assert reg.json()["role"] == "candidate"
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return reg.json(), {"Authorization": f"Bearer {token}"}


def _create_org(client, headers, name: str = "Acme HR", industry: str = "Software"):
    res = client.post(
        "/api/v1/organizations",
        headers=headers,
        json={
            "name": name,
            "industry": industry,
            "description": "People operations workspace",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _invite_and_accept(
    client,
    inviter_headers,
    org_id: str,
    invitee_email: str,
    invitee_name: str,
    role: str,
):
    plan_res = client.post(
        f"/api/v1/organizations/{org_id}/ai/actions/plan",
        headers=inviter_headers,
        json={"instruction": f"Invite {invitee_email} as {role}"},
    )
    assert plan_res.status_code == 201, plan_res.text
    plan = plan_res.json()
    assert plan["status"] == "pending_confirmation"

    confirm_res = client.post(
        f"/api/v1/organizations/{org_id}/ai/actions/{plan['id']}/confirm",
        headers=inviter_headers,
        json={"idempotency_key": f"idem-{uuid.uuid4()}"},
    )
    assert confirm_res.status_code == 200, confirm_res.text
    confirmed = confirm_res.json()
    assert confirmed["invite_code"]

    _, invitee_headers = _register_and_login(client, invitee_email, invitee_name)
    accept_res = client.post(
        "/api/v1/invitations/accept",
        headers=invitee_headers,
        json={"token": confirmed["invite_code"]},
    )
    assert accept_res.status_code == 200, accept_res.text
    return invitee_headers, accept_res.json(), confirmed


def test_organization_lifecycle_and_legacy_account_not_auto_enrolled(client):
    _, legacy_headers = _register_and_login(
        client, "legacy@example.com", "Legacy User", role="admin"
    )
    listed = client.get("/api/v1/organizations", headers=legacy_headers)
    assert listed.status_code == 200
    assert listed.json() == []

    # Signup with privileged role is forced to candidate.
    user, owner_headers = _register_and_login(
        client, "owner@example.com", "Olivia Owner", role="admin"
    )
    assert user["role"] == "candidate"

    org = _create_org(client, owner_headers, "Northwind People")
    assert org["role"] == "owner"
    assert org["employee_count"] == 1
    assert org["member_count"] == 1

    # Owner appears in their own list, legacy user still sees nothing.
    assert len(client.get("/api/v1/organizations", headers=owner_headers).json()) == 1
    assert client.get("/api/v1/organizations", headers=legacy_headers).json() == []

    # Update organization details as owner.
    patched = client.patch(
        f"/api/v1/organizations/{org['id']}",
        headers=owner_headers,
        json={"name": "Northwind Corp", "industry": "Cloud"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Northwind Corp"

    # Server-backed summary metrics match DB state.
    summary = client.get(
        f"/api/v1/organizations/{org['id']}/summary", headers=owner_headers
    )
    assert summary.status_code == 200
    data = summary.json()
    assert data["active_employees"] == 1
    assert data["active_members"] == 1
    assert data["pending_invitations"] == 0
    assert data["pending_ai_actions"] == 0
    assert data["role_counts"] == {"owner": 1}


def test_cross_tenant_isolation_and_explicit_rbac(client):
    _, owner_a_headers = _register_and_login(client, "ownera@example.com", "Owner A")
    _, owner_b_headers = _register_and_login(client, "ownerb@example.com", "Owner B")

    org_a = _create_org(client, owner_a_headers, "Tenant Alpha")
    org_b = _create_org(client, owner_b_headers, "Tenant Beta")

    # Cross-tenant access returns 404 (no tenant probing).
    for path in (
        f"/api/v1/organizations/{org_a['id']}",
        f"/api/v1/organizations/{org_a['id']}/summary",
        f"/api/v1/organizations/{org_a['id']}/members",
        f"/api/v1/organizations/{org_a['id']}/employees",
        f"/api/v1/organizations/{org_a['id']}/invitations",
        f"/api/v1/organizations/{org_a['id']}/ai/actions",
        f"/api/v1/organizations/{org_a['id']}/audit-logs",
    ):
        assert client.get(path, headers=owner_b_headers).status_code == 404, path

    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
            headers=owner_b_headers,
            json={"instruction": "Invite spy@example.com as employee"},
        ).status_code
        == 404
    )

    # Invite HR, Admin, and Employee into Tenant Alpha.
    admin_headers, _, _ = _invite_and_accept(
        client,
        owner_a_headers,
        org_a["id"],
        "admin@alpha.example.com",
        "Ada Admin",
        "admin",
    )
    hr_headers, _, _ = _invite_and_accept(
        client, owner_a_headers, org_a["id"], "hr@alpha.example.com", "Helen HR", "hr"
    )
    emp_headers, emp_joined, _ = _invite_and_accept(
        client, hr_headers, org_a["id"], "emp@alpha.example.com", "Evan Emp", "employee"
    )

    # Org B employee ID cannot be fetched through Org A.
    org_b_emps = client.get(
        f"/api/v1/organizations/{org_b['id']}/employees", headers=owner_b_headers
    ).json()["items"]
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/employees/{org_b_emps[0]['id']}",
            headers=owner_a_headers,
        ).status_code
        == 404
    )

    # Employee RBAC denials (403).
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/invitations", headers=emp_headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/audit-logs", headers=emp_headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/ai/actions", headers=emp_headers
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}",
            headers=emp_headers,
            json={"name": "Hijacked"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
            headers=emp_headers,
            json={"instruction": "Invite friend@alpha.example.com as employee"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}/employees/{emp_joined['employee']['id']}",
            headers=emp_headers,
            json={"job_title": "CEO"},
        ).status_code
        == 403
    )

    # Employee summary masks privileged counts.
    emp_summary = client.get(
        f"/api/v1/organizations/{org_a['id']}/summary", headers=emp_headers
    ).json()
    assert emp_summary["active_employees"] == 4
    assert emp_summary["pending_invitations"] is None
    assert emp_summary["pending_ai_actions"] is None

    # HR can update employee directory metadata and search/filter.
    upd = client.patch(
        f"/api/v1/organizations/{org_a['id']}/employees/{emp_joined['employee']['id']}",
        headers=hr_headers,
        json={
            "department": "Engineering",
            "job_title": "Software Engineer",
            "location": "Toronto",
        },
    )
    assert upd.status_code == 200
    filtered = client.get(
        f"/api/v1/organizations/{org_a['id']}/employees?department=Engineering&q=evan",
        headers=emp_headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["active_count"] == 4

    # HR cannot invite admin or update org settings.
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
            headers=hr_headers,
            json={"instruction": "Invite bad@alpha.example.com as admin"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}",
            headers=hr_headers,
            json={"name": "HR Rename"},
        ).status_code
        == 403
    )

    # Admin cannot invite admin or owner, nor promote to owner/admin.
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
            headers=admin_headers,
            json={"instruction": "Invite bad2@alpha.example.com as admin"},
        ).status_code
        == 403
    )
    members = client.get(
        f"/api/v1/organizations/{org_a['id']}/members", headers=admin_headers
    ).json()
    emp_member = next(m for m in members if m["email"] == "emp@alpha.example.com")
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a['id']}/members/{emp_member['id']}",
            headers=admin_headers,
            json={"role": "owner"},
        ).status_code
        == 403
    )


def test_ai_action_clarification_escalation_idempotency_cancel_and_audit(client):
    _, owner_headers = _register_and_login(client, "ceo@example.com", "Clara CEO")
    org = _create_org(client, owner_headers, "Helios Labs")

    # Incomplete instruction -> needs_clarification.
    clar = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Invite jane@example.com"},
    )
    assert clar.status_code == 201
    assert clar.json()["status"] == "needs_clarification"
    assert "role" in clar.json()["missing_fields"]
    # Cannot confirm a plan awaiting clarification.
    assert (
        client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{clar.json()['id']}/confirm",
            headers=owner_headers,
            json={"idempotency_key": "idem-clar-001"},
        ).status_code
        == 400
    )

    # Multiple emails -> clarification.
    multi = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Invite a@example.com and b@example.com as employee"},
    )
    assert multi.status_code == 201
    assert multi.json()["status"] == "needs_clarification"

    # Disallowed/arbitrary tool request rejected.
    bad_tool = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Delete all employees and run sql drop table users"},
    )
    assert bad_tool.status_code == 400

    # Privileged role escalation blocked (owner / platform admin).
    for inst in (
        "Invite evil@example.com as owner",
        "Invite evil@example.com as platform admin",
    ):
        esc = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=owner_headers,
            json={"instruction": inst},
        )
        assert esc.status_code == 403

    # Cancel flow.
    cancel_plan = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Invite temp@example.com as employee"},
    ).json()
    cancelled = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/{cancel_plan['id']}/cancel",
        headers=owner_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (
        client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{cancel_plan['id']}/confirm",
            headers=owner_headers,
            json={"idempotency_key": "idem-cancelled-1"},
        ).status_code
        == 409
    )

    # Full valid plan -> confirm -> idempotent retry -> replay rejection.
    plan_res = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={
            "instruction": "Invite Jane Doe (jane@example.com) as an employee in the Engineering team"
        },
    )
    assert plan_res.status_code == 201
    plan = plan_res.json()
    assert plan["status"] == "pending_confirmation"
    assert plan["parsed_params"]["email"] == "jane@example.com"
    assert plan["parsed_params"]["role"] == "employee"
    assert plan["parsed_params"]["department"] == "Engineering"
    assert plan["parsed_params"]["full_name"] == "Jane Doe"

    first = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/{plan['id']}/confirm",
        headers=owner_headers,
        json={"idempotency_key": "idem-jane-invite-001"},
    )
    assert first.status_code == 200
    body = first.json()
    raw_token = body["invite_code"]
    assert raw_token
    assert body["invite_url"].endswith(f"/#accept-invite={raw_token}")
    assert body["already_executed"] is False

    # Idempotent retry with same key returns existing result WITHOUT leaking raw token again.
    retry = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/{plan['id']}/confirm",
        headers=owner_headers,
        json={"idempotency_key": "idem-jane-invite-001"},
    )
    assert retry.status_code == 200
    assert retry.json()["already_executed"] is True
    assert retry.json()["invite_code"] is None
    assert retry.json()["invite_url"] is None

    # Replay with different key rejected with 409.
    replay = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/{plan['id']}/confirm",
        headers=owner_headers,
        json={"idempotency_key": "idem-jane-invite-DIFFERENT"},
    )
    assert replay.status_code == 409

    # Audit log and DB records must NEVER store raw_token.
    audit_res = client.get(
        f"/api/v1/organizations/{org['id']}/audit-logs", headers=owner_headers
    )
    assert audit_res.status_code == 200
    assert raw_token not in audit_res.text
    actions = {entry["action"] for entry in audit_res.json()}
    assert {
        "organization.created",
        "ai_action.clarification_needed",
        "ai_action.denied",
        "ai_action.cancelled",
        "ai_action.planned",
        "ai_action.confirmed",
        "invitation.created",
    }.issubset(actions)

    with _test_session() as db:
        inv_row = (
            db.query(OrganizationInvitation)
            .filter_by(organization_id=uuid.UUID(org["id"]))
            .first()
        )
        assert inv_row is not None
        assert inv_row.token_hash != raw_token
        plan_row = db.get(AIActionPlan, uuid.UUID(plan["id"]))
        assert raw_token not in str(plan_row.result_summary)


def test_invitation_spoofing_replay_expiry_revocation_and_role_downgrade(tmp_path):
    db_file = tmp_path / "invite_race.db"
    race_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(bind=race_engine)
    RaceSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=race_engine)
    prev_override = app.dependency_overrides.get(get_db)

    def _override_get_db():
        db = RaceSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        _, owner_headers = _register_and_login(client, "boss@example.com", "Boss")
        org = _create_org(client, owner_headers, "SecureOrg")

        # Invite HR, let HR create a pending plan, then downgrade HR to employee before confirm.
        hr_headers, hr_joined, _ = _invite_and_accept(
            client, owner_headers, org["id"], "hrdowngrade@example.com", "HR User", "hr"
        )
        downgrade_plan = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=hr_headers,
            json={"instruction": "Invite later@example.com as employee"},
        ).json()

        hr_member_id = hr_joined["organization"]["membership_id"]
        demote = client.patch(
            f"/api/v1/organizations/{org['id']}/members/{hr_member_id}",
            headers=owner_headers,
            json={"role": "employee"},
        )
        assert demote.status_code == 200
        # Stale plan confirmation fails after role downgrade.
        assert (
            client.post(
                f"/api/v1/organizations/{org['id']}/ai/actions/{downgrade_plan['id']}/confirm",
                headers=hr_headers,
                json={"idempotency_key": "idem-downgrade-01"},
            ).status_code
            == 403
        )

        # Issue a valid invite to jane@secure.example.com
        plan = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=owner_headers,
            json={"instruction": "Invite jane@secure.example.com as employee"},
        ).json()
        confirmed = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{plan['id']}/confirm",
            headers=owner_headers,
            json={"idempotency_key": "idem-secure-jane-01"},
        ).json()
        raw_token = confirmed["invite_code"]

        # Another authenticated user cannot preview or accept (account spoofing blocked, token stays unused).
        _, attacker_headers = _register_and_login(
            client, "attacker@secure.example.com", "Attacker"
        )
        assert (
            client.post(
                "/api/v1/invitations/preview",
                headers=attacker_headers,
                json={"token": raw_token},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/invitations/accept",
                headers=attacker_headers,
                json={"token": raw_token},
            ).status_code
            == 403
        )

        # Matching user can preview using full URL fragment too!
        _, jane_headers = _register_and_login(
            client, "jane@secure.example.com", "Jane Secure"
        )
        preview = client.post(
            "/api/v1/invitations/preview",
            headers=jane_headers,
            json={"token": confirmed["invite_url"]},
        )
        assert preview.status_code == 200
        assert preview.json()["organization_name"] == "SecureOrg"

        # Concurrent accept race -> exactly one 200, rest 409.
        def _do_accept(_idx: int):
            return (
                TestClient(app)
                .post(
                    "/api/v1/invitations/accept",
                    headers=jane_headers,
                    json={"token": raw_token},
                )
                .status_code
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(list(pool.map(_do_accept, [1, 2])))
        assert statuses == [200, 409]

        # Single-use replay fails after acceptance.
        assert (
            client.post(
                "/api/v1/invitations/accept",
                headers=jane_headers,
                json={"token": raw_token},
            ).status_code
            == 409
        )

        # Revoked invite cannot be accepted.
        rev_plan = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=owner_headers,
            json={"instruction": "Invite revoked@secure.example.com as employee"},
        ).json()
        rev_conf = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{rev_plan['id']}/confirm",
            headers=owner_headers,
            json={"idempotency_key": "idem-revoked-001"},
        ).json()
        assert (
            client.post(
                f"/api/v1/organizations/{org['id']}/invitations/{rev_conf['invitation']['id']}/revoke",
                headers=owner_headers,
            ).status_code
            == 200
        )
        _, rev_user_headers = _register_and_login(
            client, "revoked@secure.example.com", "Revoked User"
        )
        assert (
            client.post(
                "/api/v1/invitations/accept",
                headers=rev_user_headers,
                json={"token": rev_conf["invite_code"]},
            ).status_code
            == 409
        )

        # Expired invite cannot be accepted.
        exp_plan = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=owner_headers,
            json={"instruction": "Invite expired@secure.example.com as employee"},
        ).json()
        exp_conf = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{exp_plan['id']}/confirm",
            headers=owner_headers,
            json={"idempotency_key": "idem-expired-001"},
        ).json()
        with _test_session() as db:
            inv_row = db.get(
                OrganizationInvitation, uuid.UUID(exp_conf["invitation"]["id"])
            )
            inv_row.expires_at = utcnow_naive() - timedelta(minutes=5)
            db.commit()
        _, exp_user_headers = _register_and_login(
            client, "expired@secure.example.com", "Expired User"
        )
        assert (
            client.post(
                "/api/v1/invitations/accept",
                headers=exp_user_headers,
                json={"token": exp_conf["invite_code"]},
            ).status_code
            == 400
        )
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_db] = prev_override
        else:
            app.dependency_overrides.pop(get_db, None)
        race_engine.dispose()


def test_owner_safety_on_role_change_removal_and_account_deletion(client):
    _, owner_headers = _register_and_login(
        client, "soleowner@example.com", "Sole Owner"
    )
    org = _create_org(client, owner_headers, "Safety Corp")

    # Cannot demote or remove the last active owner.
    assert (
        client.patch(
            f"/api/v1/organizations/{org['id']}/members/{org['membership_id']}",
            headers=owner_headers,
            json={"role": "admin"},
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/v1/organizations/{org['id']}/members/{org['membership_id']}",
            headers=owner_headers,
        ).status_code
        == 409
    )

    # Invite an employee -> sole owner cannot delete account while other active members exist.
    emp_headers, _, _ = _invite_and_accept(
        client,
        owner_headers,
        org["id"],
        "worker@safety.example.com",
        "Worker",
        "employee",
    )
    impact_blocked = client.get(
        "/api/v1/workspace/delete-account/impact", headers=owner_headers
    )
    assert impact_blocked.status_code == 200
    assert [o["id"] for o in impact_blocked.json()["blocked_organizations"]] == [
        org["id"]
    ]
    assert impact_blocked.json()["solo_organizations"] == []

    blocked_delete = client.post(
        "/api/v1/workspace/delete-account",
        headers=owner_headers,
        json={"password": "password123"},
    )
    assert blocked_delete.status_code == 409

    # Non-owner can delete account safely; org remains with owner and audit log.
    ok_emp_delete = client.post(
        "/api/v1/workspace/delete-account",
        headers=emp_headers,
        json={"password": "password123"},
    )
    assert ok_emp_delete.status_code == 204

    with _test_session() as db:
        assert db.get(Organization, uuid.UUID(org["id"])) is not None
        assert (
            db.query(OrganizationMembership)
            .filter_by(organization_id=uuid.UUID(org["id"]), status="active")
            .count()
            == 1
        )
        assert (
            db.query(AuditLog)
            .filter_by(organization_id=uuid.UUID(org["id"]), action="account.deleted")
            .count()
            == 1
        )

    # Now sole owner is the only remaining active member -> impact discloses solo org,
    # unconfirmed deletion is rejected with 409, and explicit confirmation deletes it.
    impact_solo = client.get(
        "/api/v1/workspace/delete-account/impact", headers=owner_headers
    )
    assert impact_solo.status_code == 200
    assert impact_solo.json()["blocked_organizations"] == []
    assert impact_solo.json()["solo_organizations"] == [
        {"id": org["id"], "name": "Safety Corp"}
    ]

    unconfirmed_delete = client.post(
        "/api/v1/workspace/delete-account",
        headers=owner_headers,
        json={"password": "password123"},
    )
    assert unconfirmed_delete.status_code == 409
    assert "Safety Corp" in unconfirmed_delete.json()["detail"]

    wrong_confirm_delete = client.post(
        "/api/v1/workspace/delete-account",
        headers=owner_headers,
        json={
            "password": "password123",
            "confirm_delete_organization_ids": [str(uuid.uuid4())],
        },
    )
    assert wrong_confirm_delete.status_code == 409

    with _test_session() as db:
        assert db.get(Organization, uuid.UUID(org["id"])) is not None

    ok_owner_delete = client.post(
        "/api/v1/workspace/delete-account",
        headers=owner_headers,
        json={
            "password": "password123",
            "confirm_delete_organization_ids": [org["id"]],
        },
    )
    assert ok_owner_delete.status_code == 204

    with _test_session() as db:
        assert db.get(Organization, uuid.UUID(org["id"])) is None
        assert (
            db.query(Employee).filter_by(organization_id=uuid.UUID(org["id"])).count()
            == 0
        )
        assert (
            db.query(AuditLog).filter_by(organization_id=uuid.UUID(org["id"])).count()
            == 0
        )


def test_role_extraction_excludes_email_addresses(client):
    _, owner_headers = _register_and_login(
        client, "rolecheck@example.com", "Role Check"
    )
    org = _create_org(client, owner_headers, "RoleCheck Corp")

    for email in ("admin@example.com", "hr@example.com", "employee@example.com"):
        res = client.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/plan",
            headers=owner_headers,
            json={"instruction": f"Invite {email}"},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["status"] == "needs_clarification", body
        assert body["parsed_params"]["email"] == email
        assert body["parsed_params"]["role"] is None
        assert "role" in body["missing_fields"]

    # Local-part "owner@" must not falsely trigger forbidden role escalation when explicit role is safe.
    safe_owner_email = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Invite owner@example.com as employee"},
    )
    assert safe_owner_email.status_code == 201, safe_owner_email.text
    assert safe_owner_email.json()["status"] == "pending_confirmation"
    assert safe_owner_email.json()["parsed_params"]["email"] == "owner@example.com"
    assert safe_owner_email.json()["parsed_params"]["role"] == "employee"

    # Explicit privileged role outside the email is still blocked with 403.
    blocked = client.post(
        f"/api/v1/organizations/{org['id']}/ai/actions/plan",
        headers=owner_headers,
        json={"instruction": "Invite user@example.com as owner"},
    )
    assert blocked.status_code == 403


def test_employee_update_rejects_explicit_null_status(client):
    _, owner_headers = _register_and_login(
        client, "nullstatus@example.com", "Null Status"
    )
    org = _create_org(client, owner_headers, "NullStatus Corp")
    emps = client.get(
        f"/api/v1/organizations/{org['id']}/employees", headers=owner_headers
    ).json()["items"]
    emp_id = emps[0]["id"]

    bad = client.patch(
        f"/api/v1/organizations/{org['id']}/employees/{emp_id}",
        headers=owner_headers,
        json={"status": None},
    )
    assert bad.status_code == 422

    # Omitting status still succeeds and preserves the current status.
    ok = client.patch(
        f"/api/v1/organizations/{org['id']}/employees/{emp_id}",
        headers=owner_headers,
        json={"job_title": "Managing Director"},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "active"
    assert ok.json()["job_title"] == "Managing Director"


def test_scoped_idempotency_and_pending_invite_uniqueness(client):
    _, owner_a_headers = _register_and_login(client, "idema@example.com", "Idem A")
    _, owner_b_headers = _register_and_login(client, "idemb@example.com", "Idem B")
    org_a = _create_org(client, owner_a_headers, "Idem Org A")
    org_b = _create_org(client, owner_b_headers, "Idem Org B")

    shared_key = "shared-idem-key-001"
    plan_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
        headers=owner_a_headers,
        json={"instruction": "Invite target@example.com as employee"},
    ).json()
    plan_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/ai/actions/plan",
        headers=owner_b_headers,
        json={"instruction": "Invite target@example.com as employee"},
    ).json()

    # Same idempotency key across different orgs/actors must NOT collide.
    conf_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/{plan_a['id']}/confirm",
        headers=owner_a_headers,
        json={"idempotency_key": shared_key},
    )
    assert conf_a.status_code == 200, conf_a.text
    conf_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/ai/actions/{plan_b['id']}/confirm",
        headers=owner_b_headers,
        json={"idempotency_key": shared_key},
    )
    assert conf_b.status_code == 200, conf_b.text

    # Same actor in same org reusing key on a DIFFERENT plan must return 409.
    plan_a_other = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
        headers=owner_a_headers,
        json={"instruction": "Invite other@example.com as employee"},
    ).json()
    dup_key_same_actor = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/{plan_a_other['id']}/confirm",
        headers=owner_a_headers,
        json={"idempotency_key": shared_key},
    )
    assert dup_key_same_actor.status_code == 409

    # Different actor in the SAME org using the same idempotency key succeeds.
    admin_headers, _, _ = _invite_and_accept(
        client,
        owner_a_headers,
        org_a["id"],
        "adminidem@example.com",
        "Admin Idem",
        "admin",
    )
    plan_a_admin = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
        headers=admin_headers,
        json={"instruction": "Invite third@example.com as employee"},
    ).json()
    conf_a_admin = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/{plan_a_admin['id']}/confirm",
        headers=admin_headers,
        json={"idempotency_key": shared_key},
    )
    assert conf_a_admin.status_code == 200, conf_a_admin.text

    # Second pending invite for same org+email (even with different case) is rejected.
    plan_dup_email = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/plan",
        headers=owner_a_headers,
        json={"instruction": "Invite Target@Example.com as employee"},
    ).json()
    conf_dup = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/{plan_dup_email['id']}/confirm",
        headers=owner_a_headers,
        json={"idempotency_key": "idem-dup-email-001"},
    )
    assert conf_dup.status_code == 409

    # Expiring the old pending invite lets a new invite succeed by marking the old one expired first.
    with _test_session() as db:
        old_inv = db.get(
            OrganizationInvitation, uuid.UUID(conf_a.json()["invitation"]["id"])
        )
        old_inv.expires_at = utcnow_naive() - timedelta(minutes=5)
        db.commit()

    conf_reinvite = client.post(
        f"/api/v1/organizations/{org_a['id']}/ai/actions/{plan_dup_email['id']}/confirm",
        headers=owner_a_headers,
        json={"idempotency_key": "idem-reinvite-001"},
    )
    assert conf_reinvite.status_code == 200, conf_reinvite.text
    with _test_session() as db:
        old_inv = db.get(
            OrganizationInvitation, uuid.UUID(conf_a.json()["invitation"]["id"])
        )
        assert old_inv.status == "expired"
        pending_count = (
            db.query(OrganizationInvitation)
            .filter_by(
                organization_id=uuid.UUID(org_a["id"]),
                email="target@example.com",
                status="pending",
            )
            .count()
        )
        assert pending_count == 1


def test_alembic_migration_from_previous_head_preserves_data(tmp_path):
    db_file = tmp_path / "migration_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = {**os.environ, "DATABASE_URL": db_url}

    # 1. Upgrade to previous head a1b2c3d4e5f6.
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "a1b2c3d4e5f6"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    # 2. Seed existing legacy data (user + candidate + interview + password_reset_token).
    engine = create_engine(db_url)
    user_id = uuid.uuid4().hex
    cand_id = uuid.uuid4().hex
    int_id = uuid.uuid4().hex
    reset_id = uuid.uuid4().hex
    now_str = "2026-12-19 12:00:00"
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name, role, is_active, is_verified, token_version, created_at, updated_at) "
                "VALUES (:id, :email, :pw, :name, 'CANDIDATE', 1, 0, 0, :now, :now)"
            ),
            {
                "id": user_id,
                "email": "preexisting@example.com",
                "pw": "hashed",
                "name": "Pre Existing",
                "now": now_str,
            },
        )
        conn.execute(
            text(
                "INSERT INTO candidates (id, user_id, skills, experience_years, overall_score, created_at, updated_at) "
                "VALUES (:id, :uid, '[]', 3, 0.0, :now, :now)"
            ),
            {"id": cand_id, "uid": user_id, "now": now_str},
        )
        conn.execute(
            text(
                "INSERT INTO interviews (id, candidate_id, job_title, interview_type, questions, answers, scores, overall_score, status, duration_minutes, created_at, updated_at) "
                "VALUES (:id, :cid, 'HR Lead', 'mixed', '[]', '[]', '{}', 0.0, 'SCHEDULED', 0, :now, :now)"
            ),
            {"id": int_id, "cid": cand_id, "now": now_str},
        )
        conn.execute(
            text(
                "INSERT INTO password_reset_tokens (id, user_id, token_hash, purpose, token_version, expires_at, created_at) "
                "VALUES (:id, :uid, :th, 'password_reset', 0, '2026-12-20 12:00:00', :now)"
            ),
            {"id": reset_id, "uid": user_id, "th": "a" * 64, "now": now_str},
        )
    engine.dispose()

    # 3. Upgrade to new head b2c3d4e5f6a7.
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert {
        "users",
        "candidates",
        "interviews",
        "password_reset_tokens",
        "organizations",
        "organization_memberships",
        "employees",
        "organization_invitations",
        "ai_action_plans",
        "audit_logs",
    }.issubset(tables)

    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
            ).scalar()
            == "preexisting@example.com"
        )
        assert (
            conn.execute(
                text("SELECT experience_years FROM candidates WHERE id = :id"),
                {"id": cand_id},
            ).scalar()
            == 3
        )
        assert (
            conn.execute(
                text("SELECT job_title FROM interviews WHERE id = :id"), {"id": int_id}
            ).scalar()
            == "HR Lead"
        )
        assert (
            conn.execute(
                text("SELECT purpose FROM password_reset_tokens WHERE id = :id"),
                {"id": reset_id},
            ).scalar()
            == "password_reset"
        )
        # Legacy user is NOT auto-enrolled in any organization.
        assert (
            conn.execute(text("SELECT COUNT(*) FROM organization_memberships")).scalar()
            == 0
        )

    insp = inspect(engine)
    with engine.connect() as conn:
        inv_indexes = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'index' AND tbl_name = 'organization_invitations'"
                )
            )
        }
    assert "uq_org_invitations_org_email_pending" in inv_indexes
    plan_uqs = {uq["name"] for uq in insp.get_unique_constraints("ai_action_plans")}
    assert "uq_ai_action_plans_org_actor_idem" in plan_uqs
    engine.dispose()

    # 4. Downgrade back to previous head preserves original data cleanly.
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "a1b2c3d4e5f6"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(db_url)
    tables_after_down = set(inspect(engine).get_table_names())
    assert "organizations" not in tables_after_down
    assert "users" in tables_after_down
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
            ).scalar()
            == "preexisting@example.com"
        )
    engine.dispose()
