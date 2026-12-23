from datetime import date, datetime

from app.routes import leave, shifts
from tests.test_jobs import _setup_org_team
from tests.test_leave import POLICY, payload
from tests.test_organizations import _create_org


def test_shifts(client, monkeypatch):
    monkeypatch.setattr(shifts, "utcnow_naive", lambda: datetime(2030, 1, 1))
    monkeypatch.setattr(leave, "today", lambda: date(2030, 1, 1))
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}"
    root = base + "/shifts"

    def schedule(actor):
        return client.get(root, headers=actor).json()

    people = {p["name"]: p["id"] for p in schedule(hr)["people"]}
    body = dict(
        employee_id=people["Eli Employee"],
        starts_at="2030-01-03T22:00:00Z",
        ends_at="2030-01-04T02:00:00Z",
    )

    def post(path, actor, data, code):
        r = client.post(path, headers=actor, json=data)
        assert r.status_code == code, r.text
        return r.json()

    post(root, worker, body, 403)
    other = _create_org(client, owner, "Second company")
    post(f"/api/v1/organizations/{other['id']}/shifts", owner, body, 404)
    post(root, hr, dict(body, starts_at="2030-01-03T21:00:00"), 422)
    shift = post(root, hr, body, 201)
    post(root, hr, body, 409)
    post(root, hr, dict(body, employee_id=people["Olivia Owner"]), 201)
    assert not schedule(worker)["people"] and len(schedule(worker)["items"]) == 1
    path = root + "/" + shift["id"]
    post(
        path + "/reschedule",
        admin,
        dict(body, expected_revision=1, starts_at="2030-01-03T23:00:00Z"),
        200,
    )
    post(path + "/cancel", hr, {"expected_revision": 1}, 409)
    post(base + "/leave/policy", owner, POLICY, 200)
    plan = post(base + "/leave/preview", worker, {"prompt": "leave 2030-01-04"}, 200)
    req = post(base + "/leave/requests", worker, payload(plan), 200)
    approve = base + "/leave/requests/" + req["id"] + "/approve"
    post(approve, hr, {}, 409)
    post(path + "/cancel", hr, {"expected_revision": 2}, 200)
    assert schedule(worker)["items"][0]["cancelled"]
    post(approve, hr, {}, 200)
    post(root, hr, body, 409)
    post(root, hr, dict(body, ends_at="2030-01-04T00:00:00Z"), 201)
