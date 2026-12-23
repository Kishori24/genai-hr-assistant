"""Tests for Internal Announcements, Departments Hierarchy, Overtime summary, and Alembic migration."""

import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _invite_and_accept


def test_announcements_targeting_reads_and_inbox(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    other_org = client.post(
        "/api/v1/organizations",
        headers=owner,
        json={"name": "Other Ann Co", "industry": "IT"},
    ).json()
    base = f"/api/v1/organizations/{org['id']}/announcements"

    # Employee cannot publish (403).
    assert (
        client.post(
            base,
            headers=worker,
            json={"title": "Unauthorized", "body": "Nope not allowed"},
        ).status_code
        == 403
    )

    # HR publishes org-wide pinned announcement + staff-only announcement.
    a_all = client.post(
        base,
        headers=hr,
        json={
            "title": "Q1 Townhall",
            "body": "Join us Friday at 3 PM UTC for Q1 updates.",
            "priority": "important",
            "audience": "all",
            "pinned": True,
        },
    )
    assert a_all.status_code == 201, a_all.text
    a_staff = client.post(
        base,
        headers=hr,
        json={
            "title": "HR Audit Prep",
            "body": "Confidential staff-only audit reminder.",
            "priority": "urgent",
            "audience": "staff",
        },
    )
    assert a_staff.status_code == 201

    # Employee sees ONLY org-wide announcement; unread_count == 1.
    emp_list = client.get(base, headers=worker).json()
    assert emp_list["unread_count"] == 1
    assert [i["title"] for i in emp_list["items"]] == ["Q1 Townhall"]
    assert emp_list["items"][0]["read_count"] is None

    # Activity inbox shows unread announcement for employee.
    inbox = client.get(
        f"/api/v1/organizations/{org['id']}/activity", headers=worker
    ).json()["inbox"]
    assert any(x["page"] == "Announcements" for x in inbox)

    # Employee cannot acknowledge staff-only announcement (404).
    assert (
        client.post(f"{base}/{a_staff.json()['id']}/read", headers=worker).status_code
        == 404
    )

    # Employee acknowledges org-wide announcement -> unread drops to 0; HR sees read_count == 1.
    assert (
        client.post(f"{base}/{a_all.json()['id']}/read", headers=worker).status_code
        == 200
    )
    assert client.get(base, headers=worker).json()["unread_count"] == 0
    hr_items = {i["title"]: i for i in client.get(base, headers=hr).json()["items"]}
    assert hr_items["Q1 Townhall"]["read_count"] == 1

    # Cross-tenant isolation (404).
    assert (
        client.post(
            f"/api/v1/organizations/{other_org['id']}/announcements/{a_all.json()['id']}/read",
            headers=owner,
        ).status_code
        == 404
    )

    # Pin toggle & delete.
    assert (
        client.patch(
            f"{base}/{a_all.json()['id']}", headers=hr, json={"pinned": False}
        ).json()["pinned"]
        is False
    )
    assert (
        client.delete(f"{base}/{a_staff.json()['id']}", headers=hr).status_code == 204
    )


def test_departments_hierarchy_cycles_and_reparent(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}/departments"
    assert (
        client.post(base, headers=worker, json={"name": "Rogue Team"}).status_code
        == 403
    )

    eng = client.post(
        base, headers=hr, json={"name": "Engineering", "code": "eng"}
    ).json()
    assert eng["code"] == "ENG"
    # Duplicate name (case-insensitive) rejected (409).
    assert (
        client.post(base, headers=hr, json={"name": "engineering"}).status_code == 409
    )

    plat = client.post(
        base, headers=hr, json={"name": "Platform", "parent_id": eng["id"]}
    ).json()
    infra = client.post(
        base, headers=hr, json={"name": "Infra", "parent_id": plat["id"]}
    ).json()

    # Cycle rejected (422): setting Engineering parent to Infra!
    assert (
        client.patch(
            f"{base}/{eng['id']}", headers=hr, json={"parent_id": infra["id"]}
        ).status_code
        == 422
    )

    # Deleting middle node (Platform) safely reparents Infra to Engineering!
    assert client.delete(f"{base}/{plat['id']}", headers=hr).status_code == 204
    items = {d["name"]: d for d in client.get(base, headers=worker).json()["items"]}
    assert items["Infra"]["parent_id"] == eng["id"]


def test_attendance_overview_includes_overtime_fields(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    res = client.get(f"/api/v1/organizations/{org['id']}/attendance", headers=worker)
    assert res.status_code == 200
    data = res.json()
    for key in (
        "approved_week_seconds",
        "regular_week_seconds",
        "overtime_week_seconds",
    ):
        assert key in data and isinstance(data[key], int) and data[key] >= 0


def test_org_ops_migration_roundtrip(tmp_path):
    db_path = tmp_path / "ops_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "9a47f8a9b0c1"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "ab58a9b0c1d2"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "9a47f8a9b0c1"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = sa.create_engine(url)
    tables = sa.inspect(engine).get_table_names()
    assert "hr_announcements" not in tables and "departments" not in tables
    engine.dispose()
