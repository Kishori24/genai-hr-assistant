"""PostgreSQL migration and two-session concurrency tests for Orgix Phases 1–3.

Skipped automatically unless TEST_POSTGRES_URL is set to a disposable local
PostgreSQL database URL (e.g., postgresql+psycopg2://postgres:pass@127.0.0.1:54399/postgres).
"""

import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.main import app
from app.models.job_application import JobApplication
from app.models.job_interview import InterviewScorecard, JobInterview
from app.models.job_requisition import JobRequisition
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
from app.routes import organizations as org_routes
from app.routes import workspace as workspace_routes
from database import Base, get_db
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from tests.test_applications import _create_candidate_profile, _publish_job, _review
from tests.test_job_interviews import SCORECARD, _apply, _shortlist, _slot, _started

TEST_POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="TEST_POSTGRES_URL is not set; skipping PostgreSQL migration and concurrency tests.",
)


@pytest.fixture
def pg_env():
    """Provide a clean PostgreSQL schema and TestClient factory using independent sessions."""
    engine = create_engine(
        TEST_POSTGRES_URL, pool_size=10, max_overflow=10, pool_pre_ping=True
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Reset public schema cleanly for each test.
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    Base.metadata.create_all(bind=engine)

    prev_override = app.dependency_overrides.get(get_db)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db

    try:
        yield engine, SessionLocal, lambda: TestClient(app)
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_db] = prev_override
        else:
            app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _register_and_login(
    client: TestClient, email: str, full_name: str, password: str = "StrongPass123!"
):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password},
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return reg.json(), {"Authorization": f"Bearer {login.json()['access_token']}"}


def _create_org(client: TestClient, headers: dict, name: str):
    res = client.post(
        "/api/v1/organizations",
        headers=headers,
        json={"name": name, "industry": "Software"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _plan_invite(client: TestClient, headers: dict, org_id: str, email: str, role: str):
    res = client.post(
        f"/api/v1/organizations/{org_id}/ai/actions/plan",
        headers=headers,
        json={"instruction": f"Invite {email} as {role}"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _confirm_invite(
    client: TestClient,
    headers: dict,
    org_id: str,
    plan_id: str,
    idem_key: str | None = None,
):
    res = client.post(
        f"/api/v1/organizations/{org_id}/ai/actions/{plan_id}/confirm",
        headers=headers,
        json={"idempotency_key": idem_key or f"idem-{uuid.uuid4()}"},
    )
    return res


def _invite_and_accept(
    client: TestClient,
    inviter_headers: dict,
    org_id: str,
    email: str,
    name: str,
    role: str,
):
    invite_role = "admin" if role == "owner" else role
    plan = _plan_invite(client, inviter_headers, org_id, email, invite_role)
    conf = _confirm_invite(client, inviter_headers, org_id, plan["id"])
    assert conf.status_code == 200, conf.text
    invite_code = conf.json()["invite_code"]
    user, headers = _register_and_login(client, email, name)
    acc = client.post(
        "/api/v1/invitations/accept", headers=headers, json={"token": invite_code}
    )
    assert acc.status_code == 200, acc.text
    if role == "owner":
        mid = _membership_id_for_email(client, inviter_headers, org_id, email)
        prom = client.patch(
            f"/api/v1/organizations/{org_id}/members/{mid}",
            headers=inviter_headers,
            json={"role": "owner"},
        )
        assert prom.status_code == 200, prom.text
    return user, headers, acc.json(), conf.json()


def _membership_id_for_email(
    client: TestClient, headers: dict, org_id: str, email: str
) -> str:
    res = client.get(f"/api/v1/organizations/{org_id}/members", headers=headers)
    assert res.status_code == 200, res.text
    target = next(m for m in res.json() if m["email"].lower() == email.lower())
    return target["id"]


def test_postgres_alembic_migration_and_constraints():
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = {**os.environ, "DATABASE_URL": TEST_POSTGRES_URL}

    engine = create_engine(TEST_POSTGRES_URL, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    # 1. Upgrade to previous head a1b2c3d4e5f6.
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "a1b2c3d4e5f6"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    # 2. Seed legacy rows.
    engine = create_engine(TEST_POSTGRES_URL, pool_pre_ping=True)
    user_id = str(uuid.uuid4())
    cand_id = str(uuid.uuid4())
    int_id = str(uuid.uuid4())
    reset_id = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name, role, is_active, is_verified, token_version, created_at, updated_at) "
                "VALUES (:id, :email, 'hashed', 'Legacy PG', 'CANDIDATE', true, false, 0, NOW(), NOW())"
            ),
            {"id": user_id, "email": "legacy.pg@example.com"},
        )
        conn.execute(
            text(
                "INSERT INTO candidates (id, user_id, skills, experience_years, overall_score, created_at, updated_at) "
                "VALUES (:id, :uid, '[]'::json, 5, 0.0, NOW(), NOW())"
            ),
            {"id": cand_id, "uid": user_id},
        )
        conn.execute(
            text(
                "INSERT INTO interviews (id, candidate_id, job_title, interview_type, questions, answers, scores, overall_score, status, duration_minutes, created_at, updated_at) "
                "VALUES (:id, :cid, 'People Ops', 'mixed', '[]'::json, '[]'::json, '{}'::json, 0.0, 'SCHEDULED', 0, NOW(), NOW())"
            ),
            {"id": int_id, "cid": cand_id},
        )
        conn.execute(
            text(
                "INSERT INTO password_reset_tokens (id, user_id, token_hash, purpose, token_version, expires_at, created_at) "
                "VALUES (:id, :uid, :th, 'password_reset', 0, NOW() + interval '1 day', NOW())"
            ),
            {"id": reset_id, "uid": user_id, "th": "b" * 64},
        )
    engine.dispose()

    # 3. Upgrade through requisitions and applications.
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        check=True,
    )

    engine = create_engine(TEST_POSTGRES_URL, pool_pre_ping=True)
    insp = inspect(engine)
    assert insp.has_table("job_offers")
    assert insp.has_table("employee_assignments")
    assert {"uq_pay_period"} <= {
        u["name"] for u in insp.get_unique_constraints("pay_statements")
    }
    assert "payload" in {column["name"] for column in insp.get_columns("hr_documents")}
    assert "hr_profile" in {
        column["name"] for column in insp.get_columns("organization_memberships")
    }
    inv_indexes = {idx["name"] for idx in insp.get_indexes("organization_invitations")}
    assert "uq_org_invitations_org_email_pending" in inv_indexes
    plan_uqs = {uq["name"] for uq in insp.get_unique_constraints("ai_action_plans")}
    assert "uq_ai_action_plans_org_actor_idem" in plan_uqs
    assert "uq_job_requisitions_org_id" in {
        idx["name"] for idx in insp.get_indexes("job_requisitions") if idx["unique"]
    }
    assert "uq_job_applications_job_user" in {
        uq["name"] for uq in insp.get_unique_constraints("job_applications")
    }
    assert {
        "fk_job_interviews_org_application",
        "fk_job_interviews_org_interviewer",
    } == {fk["name"] for fk in insp.get_foreign_keys("job_interviews")}
    assert (
        insp.get_foreign_keys("interview_scorecards")[0]["name"]
        == "fk_scorecards_org_interview"
    )
    assert "uq_job_interviews_active" in {
        i["name"] for i in insp.get_indexes("job_interviews") if i["unique"]
    }
    assert "uq_time_open" in {
        i["name"] for i in insp.get_indexes("time_entries") if i["unique"]
    }
    assert "fk_help_member" in {
        fk["name"] for fk in insp.get_foreign_keys("help_requests")
    }
    assert "uq_policy_version" in {
        uq["name"] for uq in insp.get_unique_constraints("policy_articles")
    }

    # Verify seeded data preserved and DB constraints enforce rules directly.
    org_id = str(uuid.uuid4())
    org2_id = str(uuid.uuid4())
    with engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
            ).scalar()
            == "legacy.pg@example.com"
        )
        assert (
            conn.execute(text("SELECT COUNT(*) FROM organization_memberships")).scalar()
            == 0
        )

        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, is_active, created_at, updated_at) "
                "VALUES (:id, 'PG Org 1', 'pg-org-1', true, NOW(), NOW()), "
                "(:id2, 'PG Org 2', 'pg-org-2', true, NOW(), NOW())"
            ),
            {"id": org_id, "id2": org2_id},
        )
        conn.execute(
            text(
                "INSERT INTO organization_invitations (id, organization_id, email, role, token_hash, status, expires_at, created_at, updated_at) "
                "VALUES (:id, :oid, 'dup@example.com', 'employee', :th, 'pending', NOW() + interval '1 day', NOW(), NOW())"
            ),
            {"id": str(uuid.uuid4()), "oid": org_id, "th": "1" * 64},
        )

    job_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            JobRequisition.__table__.insert().values(
                id=job_id,
                organization_id=uuid.UUID(org_id),
                slug="test-role",
                title="Test Role",
                description="Test role for the migration",
                location="Remote",
            )
        )
    insert = JobApplication.__table__.insert().values(
        job_requisition_id=job_id,
        applicant_user_id=uuid.UUID(user_id),
        applicant_full_name="Applicant",
        applicant_email="applicant@example.com",
    )
    with pytest.raises(IntegrityError) as mismatch, engine.begin() as conn:
        conn.execute(insert.values(organization_id=uuid.UUID(org2_id)))
    assert mismatch.value.orig.diag.constraint_name == "fk_job_applications_org_job"
    with engine.begin() as conn:
        conn.execute(insert.values(organization_id=uuid.UUID(org_id)))
    with pytest.raises(IntegrityError) as duplicate, engine.begin() as conn:
        conn.execute(insert.values(organization_id=uuid.UUID(org_id)))
    assert duplicate.value.orig.diag.constraint_name == "uq_job_applications_job_user"

    # Duplicate pending invite (case-insensitive) in same org must fail.
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO organization_invitations (id, organization_id, email, role, token_hash, status, expires_at, created_at, updated_at) "
                    "VALUES (:id, :oid, 'DUP@example.com', 'employee', :th, 'pending', NOW() + interval '1 day', NOW(), NOW())"
                ),
                {"id": str(uuid.uuid4()), "oid": org_id, "th": "2" * 64},
            )

    # Scoped idempotency key: allowed across different orgs, rejected for same org+actor.
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ai_action_plans (id, organization_id, actor_user_id, action_type, raw_instruction, parsed_params, missing_fields, summary, result_summary, status, idempotency_key, expires_at, created_at, updated_at) "
                "VALUES (:id1, :oid1, :uid, 'invite_employee', 'i', '{}'::json, '[]'::json, 's', '{}'::json, 'executed', 'shared-pg-key', NOW() + interval '1 day', NOW(), NOW()), "
                "(:id2, :oid2, :uid, 'invite_employee', 'i', '{}'::json, '[]'::json, 's', '{}'::json, 'executed', 'shared-pg-key', NOW() + interval '1 day', NOW(), NOW())"
            ),
            {
                "id1": str(uuid.uuid4()),
                "id2": str(uuid.uuid4()),
                "oid1": org_id,
                "oid2": org2_id,
                "uid": user_id,
            },
        )
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ai_action_plans (id, organization_id, actor_user_id, action_type, raw_instruction, parsed_params, missing_fields, summary, result_summary, status, idempotency_key, expires_at, created_at, updated_at) "
                    "VALUES (:id, :oid, :uid, 'invite_employee', 'i', '{}'::json, '[]'::json, 's', '{}'::json, 'executed', 'shared-pg-key', NOW() + interval '1 day', NOW(), NOW())"
                ),
                {"id": str(uuid.uuid4()), "oid": org_id, "uid": user_id},
            )
    engine.dispose()

    # 4. Downgrade back to a1b2c3d4e5f6 cleanly preserves legacy data.
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "a1b2c3d4e5f6"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(TEST_POSTGRES_URL, pool_pre_ping=True)
    assert "organizations" not in set(inspect(engine).get_table_names())
    assert not inspect(engine).has_table("job_offers")
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
            ).scalar()
            == "legacy.pg@example.com"
        )
    engine.dispose()


def test_pg_concurrent_last_owner_demotion_race(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner1_h = _register_and_login(setup, "o1@demote.example.com", "Owner One")
    org = _create_org(setup, owner1_h, "Demote Race Org")
    _, owner2_h, _, _ = _invite_and_accept(
        setup, owner1_h, org["id"], "o2@demote.example.com", "Owner Two", "owner"
    )
    m1 = _membership_id_for_email(setup, owner1_h, org["id"], "o1@demote.example.com")
    m2 = _membership_id_for_email(setup, owner1_h, org["id"], "o2@demote.example.com")

    barrier = threading.Barrier(2)

    def demote(headers, mid):
        c = make_client()
        barrier.wait(timeout=10)
        return c.patch(
            f"/api/v1/organizations/{org['id']}/members/{mid}",
            headers=headers,
            json={"role": "admin"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(
            pool.map(lambda args: demote(*args), [(owner1_h, m2), (owner2_h, m1)])
        )

    assert statuses in ([200, 403], [200, 409]), statuses
    with SessionLocal() as db:
        active_owners = (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=uuid.UUID(org["id"]), role="owner", status="active"
            )
            .count()
        )
        assert active_owners == 1


def test_pg_concurrent_last_owner_removal_race(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner1_h = _register_and_login(setup, "o1@remrace.example.com", "Owner One")
    org = _create_org(setup, owner1_h, "Remove Race Org")
    _, owner2_h, _, _ = _invite_and_accept(
        setup, owner1_h, org["id"], "o2@remrace.example.com", "Owner Two", "owner"
    )
    m1 = _membership_id_for_email(setup, owner1_h, org["id"], "o1@remrace.example.com")
    m2 = _membership_id_for_email(setup, owner1_h, org["id"], "o2@remrace.example.com")

    barrier = threading.Barrier(2)

    def remove(headers, mid):
        c = make_client()
        barrier.wait(timeout=10)
        return c.delete(
            f"/api/v1/organizations/{org['id']}/members/{mid}", headers=headers
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(
            pool.map(lambda args: remove(*args), [(owner1_h, m2), (owner2_h, m1)])
        )

    assert statuses in ([204, 404], [204, 409]), statuses
    with SessionLocal() as db:
        active_owners = (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=uuid.UUID(org["id"]), role="owner", status="active"
            )
            .count()
        )
        assert active_owners == 1


def test_pg_concurrent_owner_demotion_vs_account_deletion(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner1_h = _register_and_login(setup, "o1@delrace.example.com", "Owner One")
    org = _create_org(setup, owner1_h, "Demote vs Delete Org")
    _, owner2_h, _, _ = _invite_and_accept(
        setup, owner1_h, org["id"], "o2@delrace.example.com", "Owner Two", "owner"
    )
    m1 = _membership_id_for_email(setup, owner1_h, org["id"], "o1@delrace.example.com")

    barrier = threading.Barrier(2)

    def demote_o1():
        c = make_client()
        barrier.wait(timeout=10)
        return c.patch(
            f"/api/v1/organizations/{org['id']}/members/{m1}",
            headers=owner2_h,
            json={"role": "admin"},
        ).status_code

    def delete_o2():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            "/api/v1/workspace/delete-account",
            headers=owner2_h,
            json={"password": "StrongPass123!"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(demote_o1)
        f2 = pool.submit(delete_o2)
        s_demote, s_delete = f1.result(), f2.result()

    assert (s_demote, s_delete) in {(200, 409), (409, 204)}, (s_demote, s_delete)
    with SessionLocal() as db:
        active_owners = (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=uuid.UUID(org["id"]), role="owner", status="active"
            )
            .count()
        )
        assert active_owners == 1


def test_pg_concurrent_solo_org_deletion_vs_invite_acceptance(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "solo@race.example.com", "Solo Owner")
    org = _create_org(setup, owner_h, "Solo Org Race")
    plan = _plan_invite(
        setup, owner_h, org["id"], "joiner@race.example.com", "employee"
    )
    conf = _confirm_invite(setup, owner_h, org["id"], plan["id"])
    assert conf.status_code == 200
    token = conf.json()["invite_code"]
    _, joiner_h = _register_and_login(setup, "joiner@race.example.com", "Joiner")

    barrier = threading.Barrier(2)

    def delete_solo():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            "/api/v1/workspace/delete-account",
            headers=owner_h,
            json={
                "password": "StrongPass123!",
                "confirm_delete_organization_ids": [org["id"]],
            },
        ).status_code

    def accept():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            "/api/v1/invitations/accept", headers=joiner_h, json={"token": token}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(delete_solo)
        f2 = pool.submit(accept)
        s_del, s_acc = f1.result(), f2.result()

    assert (s_del, s_acc) in {(204, 404), (409, 200)}, (s_del, s_acc)
    with SessionLocal() as db:
        org_row = db.get(Organization, uuid.UUID(org["id"]))
        if s_del == 204:
            assert org_row is None
        else:
            assert org_row is not None
            assert (
                db.query(OrganizationMembership)
                .filter_by(organization_id=uuid.UUID(org["id"]), status="active")
                .count()
                == 2
            )


def test_pg_concurrent_cancel_vs_confirm_ai_action(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "o@cancel.example.com", "Owner")
    org = _create_org(setup, owner_h, "Cancel Confirm Org")
    plan = _plan_invite(
        setup, owner_h, org["id"], "target@cancel.example.com", "employee"
    )

    barrier = threading.Barrier(2)

    def cancel():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            f"/api/v1/organizations/{org['id']}/ai/actions/{plan['id']}/cancel",
            headers=owner_h,
        ).status_code

    def confirm():
        c = make_client()
        barrier.wait(timeout=10)
        return _confirm_invite(
            c, owner_h, org["id"], plan["id"], "idem-cancel-race"
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(cancel)
        f2 = pool.submit(confirm)
        s_cancel, s_confirm = f1.result(), f2.result()

    assert (s_cancel, s_confirm) in {(200, 409), (409, 200)}, (s_cancel, s_confirm)
    with SessionLocal() as db:
        p = db.get(AIActionPlan, uuid.UUID(plan["id"]))
        inv_count = (
            db.query(OrganizationInvitation)
            .filter_by(organization_id=uuid.UUID(org["id"]))
            .count()
        )
        if s_confirm == 200:
            assert p.status == "executed"
            assert inv_count == 1
        else:
            assert p.status == "cancelled"
            assert inv_count == 0


def test_pg_concurrent_revoke_vs_accept_invitation(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "o@revoke.example.com", "Owner")
    org = _create_org(setup, owner_h, "Revoke Accept Org")
    plan = _plan_invite(
        setup, owner_h, org["id"], "target@revoke.example.com", "employee"
    )
    conf = _confirm_invite(setup, owner_h, org["id"], plan["id"])
    assert conf.status_code == 200
    inv_id = conf.json()["invitation"]["id"]
    token = conf.json()["invite_code"]
    _, target_h = _register_and_login(setup, "target@revoke.example.com", "Target")

    barrier = threading.Barrier(2)

    def revoke():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            f"/api/v1/organizations/{org['id']}/invitations/{inv_id}/revoke",
            headers=owner_h,
        ).status_code

    def accept():
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            "/api/v1/invitations/accept", headers=target_h, json={"token": token}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(revoke)
        f2 = pool.submit(accept)
        s_revoke, s_accept = f1.result(), f2.result()

    assert (s_revoke, s_accept) in {(200, 409), (409, 200)}, (s_revoke, s_accept)
    with SessionLocal() as db:
        inv = db.get(OrganizationInvitation, uuid.UUID(inv_id))
        emp_count = (
            db.query(Employee).filter_by(organization_id=uuid.UUID(org["id"])).count()
        )
        if s_accept == 200:
            assert inv.status == "accepted"
            assert emp_count == 2
        else:
            assert inv.status == "revoked"
            assert emp_count == 1


def test_pg_concurrent_duplicate_invites_two_plans_same_email(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "o@dup.example.com", "Owner")
    org = _create_org(setup, owner_h, "Dup Invite Org")
    plan1 = _plan_invite(setup, owner_h, org["id"], "same@dup.example.com", "employee")
    plan2 = _plan_invite(setup, owner_h, org["id"], "SAME@dup.example.com", "employee")

    barrier = threading.Barrier(2)

    def confirm(pid, key):
        c = make_client()
        barrier.wait(timeout=10)
        return _confirm_invite(c, owner_h, org["id"], pid, key).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(
            pool.map(
                lambda a: confirm(*a),
                [(plan1["id"], "idem-dup-1"), (plan2["id"], "idem-dup-2")],
            )
        )

    assert statuses == [200, 409], statuses
    with SessionLocal() as db:
        pending = (
            db.query(OrganizationInvitation)
            .filter_by(organization_id=uuid.UUID(org["id"]), status="pending")
            .count()
        )
        assert pending == 1


def test_pg_concurrent_ai_confirm_vs_actor_role_downgrade(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "o@authz.example.com", "Owner")
    org = _create_org(setup, owner_h, "Authz Race Org")
    _, hr_h, _, _ = _invite_and_accept(
        setup, owner_h, org["id"], "hr@authz.example.com", "HR", "hr"
    )
    hr_mid = _membership_id_for_email(setup, owner_h, org["id"], "hr@authz.example.com")
    plan = _plan_invite(setup, hr_h, org["id"], "new@authz.example.com", "employee")

    barrier = threading.Barrier(2)

    def downgrade():
        c = make_client()
        barrier.wait(timeout=10)
        return c.patch(
            f"/api/v1/organizations/{org['id']}/members/{hr_mid}",
            headers=owner_h,
            json={"role": "employee"},
        ).status_code

    def confirm():
        c = make_client()
        barrier.wait(timeout=10)
        return _confirm_invite(
            c, hr_h, org["id"], plan["id"], "idem-authz-race"
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(downgrade)
        f2 = pool.submit(confirm)
        s_down, s_conf = f1.result(), f2.result()

    assert s_down == 200
    assert s_conf in (200, 403), (s_down, s_conf)
    with SessionLocal() as db:
        p = db.get(AIActionPlan, uuid.UUID(plan["id"]))
        inv_count = (
            db.query(OrganizationInvitation)
            .filter_by(
                organization_id=uuid.UUID(org["id"]), email="new@authz.example.com"
            )
            .count()
        )
        if s_conf == 403:
            assert p.status == "pending_confirmation"
            assert inv_count == 0
        else:
            assert p.status == "executed"
            assert inv_count == 1


def test_pg_concurrent_multi_org_account_deletion_deadlock_safe(pg_env):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    _, u1_h = _register_and_login(setup, "u1@deadlock.example.com", "User One")
    org_a = _create_org(setup, u1_h, "Deadlock Org A")
    org_b = _create_org(setup, u1_h, "Deadlock Org B")
    _, u2_h, _, _ = _invite_and_accept(
        setup, u1_h, org_a["id"], "u2@deadlock.example.com", "User Two", "owner"
    )
    # Invite u2 into org_b as admin then promote to owner so both users share both orgs.
    plan_b = _plan_invite(setup, u1_h, org_b["id"], "u2@deadlock.example.com", "admin")
    conf_b = _confirm_invite(setup, u1_h, org_b["id"], plan_b["id"])
    assert conf_b.status_code == 200
    acc_b = setup.post(
        "/api/v1/invitations/accept",
        headers=u2_h,
        json={"token": conf_b.json()["invite_code"]},
    )
    assert acc_b.status_code == 200
    mid_b = _membership_id_for_email(
        setup, u1_h, org_b["id"], "u2@deadlock.example.com"
    )
    prom_b = setup.patch(
        f"/api/v1/organizations/{org_b['id']}/members/{mid_b}",
        headers=u1_h,
        json={"role": "owner"},
    )
    assert prom_b.status_code == 200, prom_b.text

    barrier = threading.Barrier(2)

    def delete_user(headers):
        c = make_client()
        barrier.wait(timeout=10)
        return c.post(
            "/api/v1/workspace/delete-account",
            headers=headers,
            json={"password": "StrongPass123!"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(delete_user, [u1_h, u2_h]))

    # Serialized cleanly on sorted org UUIDs: one succeeds, the other is blocked as last owner.
    assert statuses == [204, 409], statuses
    with SessionLocal() as db:
        for oid in (org_a["id"], org_b["id"]):
            active_owners = (
                db.query(OrganizationMembership)
                .filter_by(
                    organization_id=uuid.UUID(oid), role="owner", status="active"
                )
                .count()
            )
            assert active_owners == 1


def _wait_for_pg_lock_wait(
    engine, done_event: threading.Event, timeout: float = 3.0
) -> bool:
    """Poll pg_stat_activity until another session blocks on a lock or completes."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if done_event.is_set():
            return False
        with engine.connect() as conn:
            waiting = conn.execute(
                text(
                    "SELECT COUNT(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND pid <> pg_backend_pid() "
                    "AND wait_event_type = 'Lock'"
                )
            ).scalar()
        if waiting and waiting > 0:
            return True
        time.sleep(0.01)
    return False


def _race_at_commit(engine, first, second):
    """Hold the first real transaction open until the second waits for a PostgreSQL lock."""
    committing = threading.Event()
    release = threading.Event()
    done = threading.Event()

    @event.listens_for(engine, "commit", once=True)
    def pause_commit(_connection):
        committing.set()
        assert release.wait(timeout=10), "first transaction timed out waiting to commit"

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_request = pool.submit(first)
        try:
            assert committing.wait(timeout=5), "first request never reached commit"
            second_request = pool.submit(second)
            second_request.add_done_callback(lambda _: done.set())
            assert _wait_for_pg_lock_wait(
                engine, done, timeout=5
            ), "no PostgreSQL lock wait observed"
        finally:
            release.set()
        return first_request.result(timeout=10), second_request.result(timeout=10)


@pytest.fixture
def pg_opening(pg_env):
    _, _, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "owner@example.com", "Hiring Owner")
    org = _create_org(client, owner, "Hiring Org")
    job = _publish_job(client, org["id"], owner, owner)
    _, applicant = _register_and_login(client, "applicant@example.com", "Applicant")
    _create_candidate_profile(client, applicant)
    consent = _review(client, org, job, applicant)

    def submit():
        return make_client().post(
            f"/api/v1/careers/{org['slug']}/jobs/{job['slug']}/applications",
            headers=applicant,
            json=consent,
        )

    return org, job, owner, applicant, submit


@pytest.mark.parametrize("close_first", [True, False])
def test_pg_submission_vs_closure(pg_env, pg_opening, close_first):
    engine, SessionLocal, make_client = pg_env
    org, job, owner, _, submit = pg_opening

    def close():
        return make_client().post(
            f"/api/v1/organizations/{org['id']}/jobs/{job['id']}/close",
            headers=owner,
            json={"expected_revision": job["revision"]},
        )

    if close_first:
        closed, submitted = _race_at_commit(engine, close, submit)
        assert submitted.status_code == 409 and "closed" in submitted.text
    else:
        submitted, closed = _race_at_commit(engine, submit, close)
        assert (
            submitted.status_code == 201
            and submitted.json()["job_status"] == "published"
        )
    assert closed.status_code == 200
    with SessionLocal() as db:
        assert db.query(JobRequisition).one().status == "closed"
        assert db.query(JobApplication).count() == (0 if close_first else 1)
        assert db.query(AuditLog).filter_by(
            action="job_application.submitted"
        ).count() == (0 if close_first else 1)


@pytest.mark.parametrize("delete_first", [True, False])
def test_pg_submission_vs_account_deletion(pg_env, pg_opening, delete_first):
    engine, SessionLocal, make_client = pg_env
    _, _, _, applicant, submit = pg_opening

    def delete():
        return make_client().post(
            "/api/v1/workspace/delete-account",
            headers=applicant,
            json={"password": "StrongPass123!"},
        )

    if delete_first:
        deleted, submitted = _race_at_commit(engine, delete, submit)
        assert submitted.status_code == 401
    else:
        submitted, deleted = _race_at_commit(engine, submit, delete)
        assert submitted.status_code == 201
    assert deleted.status_code == 204
    with SessionLocal() as db:
        assert db.query(User).filter_by(email="applicant@example.com").count() == 0
        assert db.query(JobApplication).count() == 0
        audits = db.query(AuditLog).filter_by(action="job_application.submitted").all()
        assert len(audits) == (0 if delete_first else 1)
        assert all(entry.actor_user_id is None for entry in audits)


def test_pg_submission_waits_for_profile_edit_and_rejects_stale_consent(
    pg_env, pg_opening
):
    engine, SessionLocal, make_client = pg_env
    _, _, _, applicant, submit = pg_opening

    def edit():
        return make_client().put(
            "/api/v1/candidates/profile/me",
            headers=applicant,
            json={"location": "Unreviewed city"},
        )

    edited, submitted = _race_at_commit(engine, edit, submit)
    assert edited.status_code == 200
    assert submitted.status_code == 409 and "consent again" in submitted.text
    with SessionLocal() as db:
        assert db.query(JobApplication).count() == 0
        assert (
            db.query(AuditLog).filter_by(action="job_application.submitted").count()
            == 0
        )


def test_pg_duplicate_submission(pg_env, pg_opening):
    engine, SessionLocal, _ = pg_env
    _, _, _, _, submit = pg_opening
    first, second = _race_at_commit(engine, submit, submit)
    assert first.status_code == 201
    assert second.status_code == 409 and "already applied" in second.text
    with SessionLocal() as db:
        assert str(db.query(JobApplication).one().id) == first.json()["id"]
        assert (
            db.query(AuditLog)
            .filter_by(action="job_application.submitted")
            .one()
            .actor_user_id
            is None
        )


def test_pg_competing_application_stage_transitions(pg_env, pg_opening):
    engine, SessionLocal, make_client = pg_env
    org, _, owner, _, submit = pg_opening
    _, hr, _, _ = _invite_and_accept(
        make_client(), owner, org["id"], "hr@example.com", "Reviewer", "hr"
    )
    application_id = submit().json()["id"]

    def advance(headers):
        return make_client().post(
            f"/api/v1/organizations/{org['id']}/applications/{application_id}/stage",
            headers=headers,
            json={"expected_revision": 1, "status": "screening"},
        )

    first, second = _race_at_commit(engine, lambda: advance(hr), lambda: advance(owner))
    assert first.status_code == 200 and first.json()["revision"] == 2
    assert second.status_code == 409 and "current revision 2" in second.text
    with SessionLocal() as db:
        row = db.query(JobApplication).one()
        assert (row.status, row.revision) == ("screening", 2)
        audit = (
            db.query(AuditLog).filter_by(action="job_application.stage_changed").one()
        )
        assert (
            audit.actor_user_id
            == row.status_updated_by_user_id
            == db.query(User).filter_by(email="hr@example.com").one().id
        )


def test_pg_prevent_overlapping_shifts(pg_env):
    from datetime import datetime, timedelta, timezone

    engine, _, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "scheduler@example.com", "Scheduler")
    org = _create_org(client, owner, "Scheduling")
    path = f"/api/v1/organizations/{org['id']}/shifts"
    employee = client.get(path, headers=owner).json()["people"][0]["id"]
    start = datetime.now(timezone.utc) + timedelta(days=2)

    def book():
        return make_client().post(
            path,
            headers=owner,
            json={
                "employee_id": employee,
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(hours=8)).isoformat(),
            },
        )

    first, second = _race_at_commit(engine, book, book)
    assert (first.status_code, second.status_code) == (201, 409)
    assert len(client.get(path + "?mine=true", headers=owner).json()["items"]) == 1


def test_pg_prevent_overlapping_meetings(pg_env):
    from datetime import datetime, timedelta, timezone

    engine, _, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "mtg-owner@example.com", "Meeting Owner")
    org = _create_org(client, owner, "Meeting Org")
    path = f"/api/v1/organizations/{org['id']}/meetings"
    employee = client.get(path, headers=owner).json()["people"][0]["id"]
    start = datetime.now(timezone.utc) + timedelta(days=2)

    def book():
        return make_client().post(
            path,
            headers=owner,
            json={
                "title": "Concurrent Review",
                "meeting_type": "one_on_one",
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(minutes=45)).isoformat(),
                "participant_ids": [employee],
            },
        )

    first, second = _race_at_commit(engine, book, book)
    assert (first.status_code, second.status_code) == (201, 409)
    assert len(client.get(path + "?mine=true", headers=owner).json()["items"]) == 1


def test_pg_attendance_single_open_entry(pg_env):
    engine, _, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "clock-owner@example.com", "Clock Owner")
    org = _create_org(client, owner, "Clock team")
    root = f"/api/v1/organizations/{org['id']}/attendance"

    def start():
        return make_client().post(root + "/clock-in", headers=owner)

    a, b = _race_at_commit(engine, start, start)
    assert (a.status_code, b.status_code) == (201, 409)
    assert client.get(root, headers=owner).json()["open"]["id"] == a.json()["id"]


def test_pg_leave_serializes_double_submission_and_decision(pg_env, monkeypatch):
    from datetime import date

    from app.routes import leave
    from tests.test_leave import POLICY, payload

    monkeypatch.setattr(leave, "today", lambda: date(2030, 1, 1))
    engine, _, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "leave-owner@example.com", "Owner")
    org = _create_org(client, owner, "Leave team")
    _, employee, _, _ = _invite_and_accept(
        client, owner, org["id"], "worker@example.com", "Worker", "employee"
    )
    root = f"/api/v1/organizations/{org['id']}/leave"
    assert client.post(root + "/policy", headers=owner, json=POLICY).status_code == 200

    def plan():
        return payload(
            client.post(
                root + "/preview", headers=employee, json={"prompt": "leave tomorrow"}
            ).json()
        )

    first, second = plan(), plan()
    a, b = _race_at_commit(
        engine,
        lambda: make_client().post(root + "/requests", headers=employee, json=first),
        lambda: make_client().post(root + "/requests", headers=employee, json=second),
    )
    assert (a.status_code, b.status_code) == (200, 409)
    path = root + "/requests/" + a.json()["id"]
    a, b = _race_at_commit(
        engine,
        lambda: make_client().post(path + "/approve", headers=owner),
        lambda: make_client().post(path + "/reject", headers=owner),
    )
    assert (a.status_code, b.status_code) == (200, 409)
    assert (
        client.get(root + "?year=2030", headers=employee).json()["policy"]["remaining"]
        == 2
    )


def test_pg_interview_cross_tenant_candidate_overlap(pg_env, pg_opening):
    engine, SessionLocal, make_client = pg_env
    org, _, owner, applicant, submit = pg_opening
    client = make_client()
    path = f"/api/v1/organizations/{org['id']}/applications/{submit().json()['id']}"
    url = _shortlist(client, path, owner)
    reviewer = client.get(url, headers=owner).json()["interviewers"][0]
    other, headers = _register_and_login(client, "other@example.com", "Other owner")
    org2 = _create_org(client, headers, "Other hiring team")
    job2 = _publish_job(client, org2["id"], headers, headers)
    url2 = _shortlist(client, _apply(client, org2, job2, applicant), headers)
    first, second = _race_at_commit(
        engine,
        lambda: make_client().post(url, headers=owner, json=_slot(reviewer["user_id"])),
        lambda: make_client().post(url2, headers=headers, json=_slot(other["id"])),
    )
    assert first.status_code == 201 and second.status_code == 409
    with SessionLocal() as db:
        assert db.query(JobInterview).count() == 1
        assert (
            db.query(AuditLog).filter_by(action="job_interview.scheduled").count() == 1
        )


@pytest.mark.parametrize("first_action", ["demote", "delete", "cancel", "complete"])
def test_pg_interview_rechecks_assignment_and_state(pg_env, pg_opening, first_action):
    engine, SessionLocal, make_client = pg_env
    org, _, owner, applicant, submit = pg_opening
    client = make_client()
    user, hr, _, _ = _invite_and_accept(
        client, owner, org["id"], "hr@example.com", "Reviewer", "hr"
    )
    mid = _membership_id_for_email(client, owner, org["id"], user["email"])
    path = f"/api/v1/organizations/{org['id']}/applications/{submit().json()['id']}"
    url = _shortlist(client, path, owner)
    item = client.post(url, headers=owner, json=_slot(user["id"])).json()
    _started(item)
    action = f"{url}/{item['id']}"

    def complete():
        return make_client().post(
            f"{action}/complete",
            headers=hr,
            json={"expected_revision": 1, "scorecard": SCORECARD},
        )

    first, retry = _race_at_commit(
        engine,
        {
            "demote": lambda: make_client().patch(
                f"/api/v1/organizations/{org['id']}/members/{mid}",
                headers=owner,
                json={"role": "employee"},
            ),
            "delete": lambda: make_client().post(
                "/api/v1/workspace/delete-account",
                headers=hr,
                json={"password": "StrongPass123!"},
            ),
            "cancel": lambda: make_client().post(
                f"{action}/cancel", headers=owner, json={"expected_revision": 1}
            ),
            "complete": complete,
        }[first_action],
        complete,
    )
    assert first.status_code == (204 if first_action == "delete" else 200)
    assert (
        retry.status_code
        == {"demote": 403, "delete": 401, "cancel": 409, "complete": 409}[first_action]
    )
    with SessionLocal() as db:
        assert db.query(InterviewScorecard).count() == int(first_action == "complete")
        assert db.query(AuditLog).filter_by(
            action="job_interview.completed"
        ).count() == int(first_action == "complete")
        if first_action == "delete":
            row = db.query(JobInterview).one()
            assert row.status == "cancelled" and row.interviewer_user_id is None
    assert (
        client.post(
            "/api/v1/workspace/delete-account",
            headers=applicant,
            json={"password": "StrongPass123!"},
        ).status_code
        == 204
    )
    with SessionLocal() as db:
        assert (
            db.query(JobInterview).count() == db.query(InterviewScorecard).count() == 0
        )


def test_pg_deterministic_delete_account_blocks_concurrent_create_org(
    pg_env, monkeypatch
):
    engine, SessionLocal, make_client = pg_env
    setup = make_client()
    user, headers = _register_and_login(
        setup, "del-create@race.example.com", "Del Create"
    )
    user_id = uuid.UUID(user["id"])

    delete_paused = threading.Event()
    release_delete = threading.Event()
    create_done = threading.Event()
    orig_classify = workspace_routes._classify_user_organizations

    def paused_classify(*args, **kwargs):
        result = orig_classify(*args, **kwargs)
        delete_paused.set()
        assert release_delete.wait(timeout=5), "delete_account pause timed out"
        return result

    monkeypatch.setattr(
        workspace_routes, "_classify_user_organizations", paused_classify
    )

    def run_delete():
        return (
            make_client()
            .post(
                "/api/v1/workspace/delete-account",
                headers=headers,
                json={"password": "StrongPass123!"},
            )
            .status_code
        )

    def run_create():
        try:
            return (
                make_client()
                .post(
                    "/api/v1/organizations",
                    headers=headers,
                    json={"name": "Ownerless Race Org", "industry": "Software"},
                )
                .status_code
            )
        finally:
            create_done.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_del = pool.submit(run_delete)
        assert delete_paused.wait(timeout=5)
        f_create = pool.submit(run_create)
        blocked_on_lock = _wait_for_pg_lock_wait(engine, create_done, timeout=3.0)
        release_delete.set()
        s_del = f_del.result(timeout=10)
        s_create = f_create.result(timeout=10)

    assert (
        blocked_on_lock
    ), "create_organization slipped past delete_account without waiting on user lock"
    assert (s_del, s_create) == (204, 401), (s_del, s_create)
    with SessionLocal() as db:
        assert db.get(User, user_id) is None
        assert db.query(Organization).filter_by(name="Ownerless Race Org").count() == 0
        # No active organization may be left without an active owner.
        active_orgs = db.query(Organization).filter_by(is_active=True).all()
        for org in active_orgs:
            assert (
                db.query(OrganizationMembership)
                .filter_by(organization_id=org.id, role="owner", status="active")
                .count()
                >= 1
            )


def test_pg_deterministic_create_org_blocks_delete_account_and_enforces_disclosure(
    pg_env, monkeypatch
):
    engine, SessionLocal, make_client = pg_env
    setup = make_client()
    user, headers = _register_and_login(
        setup, "create-del@race.example.com", "Create Del"
    )
    user_id = uuid.UUID(user["id"])

    create_paused = threading.Event()
    release_create = threading.Event()
    delete_done = threading.Event()
    orig_record_audit = org_routes._record_audit

    def paused_record_audit(
        db, organization_id, actor_user_id, action, *args, **kwargs
    ):
        result = orig_record_audit(
            db, organization_id, actor_user_id, action, *args, **kwargs
        )
        if action == "organization.created":
            create_paused.set()
            assert release_create.wait(timeout=5), "create_organization pause timed out"
        return result

    monkeypatch.setattr(org_routes, "_record_audit", paused_record_audit)

    def run_create():
        res = make_client().post(
            "/api/v1/organizations",
            headers=headers,
            json={"name": "Disclosed Race Org", "industry": "Software"},
        )
        return res.status_code, res.json() if res.status_code == 201 else res.text

    def run_delete():
        try:
            return (
                make_client()
                .post(
                    "/api/v1/workspace/delete-account",
                    headers=headers,
                    json={"password": "StrongPass123!"},
                )
                .status_code
            )
        finally:
            delete_done.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_create = pool.submit(run_create)
        assert create_paused.wait(timeout=5)
        f_del = pool.submit(run_delete)
        blocked_on_lock = _wait_for_pg_lock_wait(engine, delete_done, timeout=3.0)
        release_create.set()
        s_create, created_body = f_create.result(timeout=10)
        s_del = f_del.result(timeout=10)

    assert (
        blocked_on_lock
    ), "delete_account did not wait for in-flight create_organization user lock"
    assert (s_create, s_del) == (201, 409), (s_create, s_del)
    with SessionLocal() as db:
        assert db.get(User, user_id) is not None
        org_id = uuid.UUID(created_body["id"])
        assert db.get(Organization, org_id) is not None
        assert (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=org_id, user_id=user_id, role="owner", status="active"
            )
            .count()
            == 1
        )


def test_pg_deterministic_delete_account_blocks_same_user_accept_invite(
    pg_env, monkeypatch
):
    engine, SessionLocal, make_client = pg_env
    setup = make_client()
    _, owner_h = _register_and_login(setup, "owner@selfacc.example.com", "Owner")
    org = _create_org(setup, owner_h, "Self Accept Race Org")
    plan = _plan_invite(
        setup, owner_h, org["id"], "invitee@selfacc.example.com", "employee"
    )
    conf = _confirm_invite(setup, owner_h, org["id"], plan["id"])
    assert conf.status_code == 200
    inv_id = uuid.UUID(conf.json()["invitation"]["id"])
    token = conf.json()["invite_code"]
    invitee, invitee_h = _register_and_login(
        setup, "invitee@selfacc.example.com", "Invitee"
    )
    invitee_id = uuid.UUID(invitee["id"])

    delete_paused = threading.Event()
    release_delete = threading.Event()
    accept_done = threading.Event()
    orig_classify = workspace_routes._classify_user_organizations

    def paused_classify(*args, **kwargs):
        result = orig_classify(*args, **kwargs)
        delete_paused.set()
        assert release_delete.wait(timeout=5), "delete_account pause timed out"
        return result

    monkeypatch.setattr(
        workspace_routes, "_classify_user_organizations", paused_classify
    )

    def run_delete():
        return (
            make_client()
            .post(
                "/api/v1/workspace/delete-account",
                headers=invitee_h,
                json={"password": "StrongPass123!"},
            )
            .status_code
        )

    def run_accept():
        try:
            return (
                make_client()
                .post(
                    "/api/v1/invitations/accept",
                    headers=invitee_h,
                    json={"token": token},
                )
                .status_code
            )
        finally:
            accept_done.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_del = pool.submit(run_delete)
        assert delete_paused.wait(timeout=5)
        f_acc = pool.submit(run_accept)
        blocked_on_lock = _wait_for_pg_lock_wait(engine, accept_done, timeout=3.0)
        release_delete.set()
        s_del = f_del.result(timeout=10)
        s_acc = f_acc.result(timeout=10)

    assert blocked_on_lock, "accept_invitation did not wait on the deleting user's lock"
    assert (s_del, s_acc) == (204, 401), (s_del, s_acc)
    with SessionLocal() as db:
        assert db.get(User, invitee_id) is None
        inv = db.get(OrganizationInvitation, inv_id)
        assert inv is not None and inv.status == "pending"
        assert (
            db.query(OrganizationMembership)
            .filter_by(organization_id=uuid.UUID(org["id"]), status="active")
            .count()
            == 1
        )


def test_pg_deterministic_delete_account_vs_same_user_ai_confirm_no_deadlock(
    pg_env, monkeypatch
):
    _, SessionLocal, make_client = pg_env
    setup = make_client()
    u1, u1_h = _register_and_login(setup, "u1@nokey.example.com", "Owner One")
    u1_id = uuid.UUID(u1["id"])
    org = _create_org(setup, u1_h, "No Key Update Org")
    _invite_and_accept(
        setup, u1_h, org["id"], "u2@nokey.example.com", "Owner Two", "owner"
    )
    plan = _plan_invite(setup, u1_h, org["id"], "target@nokey.example.com", "employee")

    user_locked = threading.Event()
    confirm_done = threading.Event()
    orig_lock_org = workspace_routes._lock_organization

    def paused_lock_org(db, org_id):
        # delete_account already holds User(u1) FOR NO KEY UPDATE here.
        user_locked.set()
        assert confirm_done.wait(
            timeout=5
        ), "confirm_ai_action blocked on user FOR NO KEY UPDATE lock"
        return orig_lock_org(db, org_id)

    monkeypatch.setattr(workspace_routes, "_lock_organization", paused_lock_org)

    def run_delete():
        return (
            make_client()
            .post(
                "/api/v1/workspace/delete-account",
                headers=u1_h,
                json={"password": "StrongPass123!"},
            )
            .status_code
        )

    def run_confirm():
        try:
            return _confirm_invite(
                make_client(), u1_h, org["id"], plan["id"], "idem-nokey"
            ).status_code
        finally:
            confirm_done.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_del = pool.submit(run_delete)
        assert user_locked.wait(timeout=5)
        f_conf = pool.submit(run_confirm)
        s_conf = f_conf.result(timeout=10)
        s_del = f_del.result(timeout=10)

    assert (s_del, s_conf) == (204, 200), (s_del, s_conf)
    with SessionLocal() as db:
        assert db.get(User, u1_id) is None
        inv = (
            db.query(OrganizationInvitation)
            .filter_by(
                organization_id=uuid.UUID(org["id"]),
                email="target@nokey.example.com",
            )
            .one()
        )
        assert inv.invited_by_user_id is None
        assert (
            db.query(OrganizationMembership)
            .filter_by(
                organization_id=uuid.UUID(org["id"]), role="owner", status="active"
            )
            .count()
            == 1
        )


def test_pg_import_revalidates_conflicting_codes(pg_env):
    engine, SessionLocal, make_client = pg_env
    client = make_client()
    _, owner = _register_and_login(client, "importer@example.com", "Importer")
    org = _create_org(client, owner, "Directory race")
    path = f"/api/v1/organizations/{org['id']}/directory-import"

    def approved(name):
        batch = {
            "source": f"Name,Mail,Code\n{name},{name}@example.com,ID04",
            "mapping": {"full_name": "Name", "email": "Mail", "employee_code": "Code"},
        }
        result = client.post(path + "/preview", headers=owner, json=batch)
        assert result.status_code == 200, result.text
        review = result.json()
        batch.update(signature=review["signature"], expires=review["expires"])
        return lambda: make_client().post(path + "/confirm", headers=owner, json=batch)

    first, second = _race_at_commit(engine, approved("first"), approved("second"))
    assert first.status_code == 200 and second.status_code == 409
    with SessionLocal() as db:
        assert (
            db.query(Employee)
            .filter_by(organization_id=uuid.UUID(org["id"]), employee_code="ID04")
            .one()
            .email
            == "first@example.com"
        )


@pytest.mark.parametrize("accept_first", [True, False])
def test_pg_offer_accept_vs_withdraw(pg_env, pg_opening, accept_first):
    from datetime import timedelta

    from tests.test_offers import complete

    engine, _, make_client = pg_env
    org, _, owner, applicant, submit = pg_opening
    client = make_client()
    reviewer, hr, _, _ = _invite_and_accept(
        client, owner, org["id"], "hr@example.com", "HR", "hr"
    )
    application_id = submit().json()["id"]
    path = f"/api/v1/organizations/{org['id']}/applications/{application_id}"
    complete(client, path, hr, {"hr": {"user_id": reviewer["id"]}})
    staff = path + "/offer"
    mine = f"/api/v1/applications/me/{application_id}/offer"
    today = utcnow_naive().date()
    draft = client.post(
        staff,
        headers=hr,
        json={
            "terms": "Private employment terms",
            "expected_revision": 0,
            "respond_by": str(today + timedelta(days=3)),
            "starts_on": str(today + timedelta(days=7)),
        },
    )
    assert draft.status_code == 200, draft.text
    assert (
        client.post(
            staff + "/issue", headers=owner, json={"expected_revision": 1}
        ).status_code
        == 200
    )

    def accept():
        return make_client().post(
            mine + "/accept", headers=applicant, json={"expected_revision": 2}
        )

    def withdraw():
        return make_client().post(
            staff + "/withdraw", headers=owner, json={"expected_revision": 2}
        )

    actions = (accept, withdraw) if accept_first else (withdraw, accept)
    winner, stale = _race_at_commit(engine, *actions)
    assert winner.status_code == 200, winner.text
    assert stale.status_code == 409, stale.text
    for url, headers in [(staff, owner), (mine, applicant)]:
        offer = client.get(url, headers=headers).json()["offer"]
        assert offer["status"] == ("accepted" if accept_first else "withdrawn")
        assert offer["revision"] == 3
