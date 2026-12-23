"""Employee onboarding checklists tests: default starter tasks, RBAC, auto-completion, revision lock, and migration."""

import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from tests.test_jobs import _setup_org_team


def test_onboarding_lifecycle_rbac_and_completion(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    root = f"/api/v1/organizations/{org['id']}/onboarding"
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli = people["Eli Employee"]

    # Employee cannot create onboarding plans (403).
    assert (
        client.post(root, headers=worker, json={"employee_id": eli}).status_code == 403
    )

    # HR creates plan with 5 standard starter tasks.
    plan_res = client.post(
        root,
        headers=hr,
        json={
            "employee_id": eli,
            "title": "Eli Day-1 Onboarding",
            "include_defaults": True,
        },
    )
    assert plan_res.status_code == 201, plan_res.text
    plan = plan_res.json()
    assert (
        plan["total_tasks"] == 5
        and plan["completed_tasks"] == 0
        and plan["status"] == "active"
    )

    # Employee sees their plan, can complete employee-owned task, CANNOT complete HR-owned task (403).
    my_plans = client.get(root, headers=worker).json()["items"]
    assert len(my_plans) == 1
    emp_task = next(t for t in my_plans[0]["tasks"] if t["owner_role"] == "employee")
    hr_task = next(t for t in my_plans[0]["tasks"] if t["owner_role"] == "hr")

    assert (
        client.patch(
            f"{root}/{plan['id']}/tasks/{hr_task['id']}",
            headers=worker,
            json={"expected_revision": hr_task["revision"], "status": "completed"},
        ).status_code
        == 403
    )

    done_emp = client.patch(
        f"{root}/{plan['id']}/tasks/{emp_task['id']}",
        headers=worker,
        json={"expected_revision": emp_task["revision"], "status": "completed"},
    )
    assert done_emp.status_code == 200 and done_emp.json()["revision"] == 2

    # Stale revision fails (409).
    assert (
        client.patch(
            f"{root}/{plan['id']}/tasks/{emp_task['id']}",
            headers=worker,
            json={"expected_revision": 1, "status": "open"},
        ).status_code
        == 409
    )

    # HR completes all remaining tasks -> plan auto-transitions to 'completed'!
    for t in plan["tasks"]:
        if t["id"] == emp_task["id"]:
            continue
        r = client.patch(
            f"{root}/{plan['id']}/tasks/{t['id']}",
            headers=hr,
            json={"expected_revision": t["revision"], "status": "completed"},
        )
        assert r.status_code == 200
    assert client.get(root, headers=hr).json()["items"][0]["status"] == "completed"

    # HR adds custom task -> plan automatically reopens to 'active'!
    added = client.post(
        f"{root}/{plan['id']}/tasks",
        headers=hr,
        json={"title": "Security training sign-off", "owner_role": "employee"},
    )
    assert added.status_code == 201
    assert client.get(root, headers=hr).json()["items"][0]["status"] == "active"

    # HR deletes plan (204).
    assert client.delete(f"{root}/{plan['id']}", headers=hr).status_code == 204
    assert client.get(root, headers=hr).json()["items"] == []


def test_onboarding_migration_roundtrip(tmp_path):
    db_path = tmp_path / "onb_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "8f36e7f8a9b0"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "9a47f8a9b0c1"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "8f36e7f8a9b0"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = sa.create_engine(url)
    tables = sa.inspect(engine).get_table_names()
    assert "onboarding_plans" not in tables and "onboarding_tasks" not in tables
    engine.dispose()
