"""Recurring shift roster template tests: CRUD, timezone-aware materialization, conflict skipping, and migration."""

import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import sqlalchemy as sa
from tests.test_jobs import _setup_org_team


def test_recurring_shift_templates_generate_and_skip_conflicts(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}/shifts"
    people = {p["name"]: p["id"] for p in client.get(base, headers=hr).json()["people"]}
    eli = people["Eli Employee"]

    # Employee cannot create templates (403).
    assert (
        client.post(
            base + "/templates",
            headers=worker,
            json={
                "employee_id": eli,
                "title": "Weekday Morning",
                "weekdays": [0, 1, 2, 3, 4],
                "start_minute": 540,
                "duration_minutes": 480,
                "timezone_name": "Asia/Kolkata",
            },
        ).status_code
        == 403
    )

    # Invalid timezone rejected (422).
    assert (
        client.post(
            base + "/templates",
            headers=hr,
            json={
                "employee_id": eli,
                "title": "Bad TZ",
                "weekdays": [0],
                "start_minute": 540,
                "duration_minutes": 480,
                "timezone_name": "Mars/Phobos",
            },
        ).status_code
        == 422
    )

    # HR creates Mon-Fri 09:00-17:00 Asia/Kolkata template.
    tpl = client.post(
        base + "/templates",
        headers=hr,
        json={
            "employee_id": eli,
            "title": "Support Morning",
            "weekdays": [0, 1, 2, 3, 4],
            "start_minute": 540,
            "duration_minutes": 480,
            "timezone_name": "Asia/Kolkata",
        },
    )
    assert tpl.status_code == 201, tpl.text
    tid = tpl.json()["id"]

    # Pick a full Monday-Sunday future week (always 5 weekday shifts).
    start = date.today() + timedelta(days=14)
    start -= timedelta(days=start.weekday())
    end = start + timedelta(days=6)

    gen1 = client.post(
        f"{base}/templates/{tid}/generate",
        headers=hr,
        json={"start_date": start.isoformat(), "end_date": end.isoformat()},
    )
    assert gen1.status_code == 200, gen1.text
    assert gen1.json() == {"created": 5, "skipped": 0}

    # Re-running the same range skips all 5 cleanly (no duplicates!).
    gen2 = client.post(
        f"{base}/templates/{tid}/generate",
        headers=hr,
        json={"start_date": start.isoformat(), "end_date": end.isoformat()},
    )
    assert gen2.status_code == 200
    assert gen2.json() == {"created": 0, "skipped": 5}

    # Employee sees their own template.
    assert len(client.get(base + "/templates", headers=worker).json()["items"]) == 1

    # Range > 62 days rejected (422).
    assert (
        client.post(
            f"{base}/templates/{tid}/generate",
            headers=hr,
            json={
                "start_date": start.isoformat(),
                "end_date": (start + timedelta(days=70)).isoformat(),
            },
        ).status_code
        == 422
    )

    # HR deletes template (204).
    assert client.delete(f"{base}/templates/{tid}", headers=hr).status_code == 204
    assert client.get(base + "/templates", headers=hr).json()["items"] == []


def test_recurring_shifts_migration_roundtrip(tmp_path):
    db_path = tmp_path / "tpl_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "7e25d6e7f8a9"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "8f36e7f8a9b0"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "7e25d6e7f8a9"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = sa.create_engine(url)
    assert "work_shift_templates" not in sa.inspect(engine).get_table_names()
    engine.dispose()
