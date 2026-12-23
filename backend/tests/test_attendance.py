from datetime import datetime, timedelta

from app.routes import attendance
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_clock_and_review(client, monkeypatch):
    org, owner, admin, hr, emp = _setup_org_team(client)
    now = datetime(2030, 1, 1, 8)
    monkeypatch.setattr(attendance, "utcnow_naive", lambda: now)
    root = f"/api/v1/organizations/{org['id']}/attendance"

    def post(actor, path, expected, revision=None, **fields):
        if revision:
            fields["expected_revision"] = revision
        result = client.post(root + path, headers=actor, json=fields)
        assert result.status_code == expected, result.text
        return result.json()

    def view(actor):
        return client.get(root, headers=actor).json()

    record = post(emp, "/clock-in", 201)
    post(emp, "/clock-in", 409)
    path = "/" + record["id"]
    now += timedelta(hours=7)
    post(hr, path + "/clock-out", 404, 1)
    post(emp, path + "/clock-out", 200, 1)
    post(emp, path + "/clock-out", 409, 1)
    change = dict(
        start="2030-01-01T07:00:00Z", end="2030-01-01T16:00:00Z", reason="Early start"
    )
    post(emp, path + "/submit", 422, 2, correction=change)
    change["end"] = "2030-01-01T15:00:00Z"
    post(emp, path + "/submit", 200, 2, correction=change)
    assert view(hr)["queue"][0]["seconds"] == 28800
    assert not view(emp)["queue"]
    post(emp, path + "/review", 403, 3, decision="approve")
    other = _create_org(client, owner, "Second team")
    assert (
        client.post(
            f"/api/v1/organizations/{other['id']}/attendance{path}/review",
            headers=owner,
            json={"decision": "approve", "expected_revision": 3},
        ).status_code
        == 404
    )
    post(hr, path + "/review", 422, 3, decision="return")
    post(hr, path + "/review", 200, 3, decision="return", note="Check times")
    assert view(emp)["history"][0]["review_note"] == "Check times"
    post(emp, path + "/submit", 200, 4, correction=change)
    post(admin, path + "/review", 409, 3, decision="approve")
    post(admin, path + "/review", 200, 5, decision="approve")
    assert view(emp)["approved_month_seconds"] == 28800
    assert view(emp)["history"][0]["recorded_start"].startswith("2030-01-01T08")
    second = "/" + post(emp, "/clock-in", 201)["id"]
    now += timedelta(hours=2)
    post(emp, second + "/clock-out", 200, 1)
    post(emp, second + "/submit", 409, 2, correction=change)
    post(emp, second + "/submit", 200, 2)
    assert view(emp)["approved_month_seconds"] == 28800
    own = "/" + post(owner, "/clock-in", 201)["id"]
    now += timedelta(minutes=1)
    post(owner, own + "/clock-out", 200, 1)
    post(owner, own + "/submit", 200, 2)
    post(owner, own + "/review", 403, 3, decision="approve")
