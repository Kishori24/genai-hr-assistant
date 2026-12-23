from datetime import date, timedelta

from tests.test_applications import _create_candidate_profile
from tests.test_job_interviews import (
    SCORECARD,
    _apply,
    _shortlist,
    _slot,
    _started,
    hiring,
)
from tests.test_organizations import _register_and_login


def complete(client, path, actor, members):
    url = _shortlist(client, path, actor)
    item = client.post(url, headers=actor, json=_slot(members["hr"]["user_id"])).json()
    _started(item)
    r = client.post(
        url + "/" + item["id"] + "/complete",
        headers=actor,
        json={"expected_revision": 1, "scorecard": SCORECARD},
    )
    assert r.status_code == 200, r.text


def test_offer_lifecycle(client, hiring):
    org, owner, admin, hr, worker, members, job, applicant, path = hiring
    base = path + "/offer"
    mine = "/api/v1/applications/me/" + path.split("/")[-1] + "/offer"
    data = dict(
        terms="Private compensation and employment terms",
        expected_revision=0,
        respond_by=str(date.today() + timedelta(days=4)),
        starts_on=str(date.today() + timedelta(days=8)),
    )

    def post(url, actor, revision, status=200):
        r = client.post(url, headers=actor, json={"expected_revision": revision})
        assert r.status_code == status, r.text

    assert client.post(base, headers=hr, json=data).status_code == 409
    complete(client, path, hr, members)
    assert client.post(base, headers=owner, json=data).status_code == 200
    assert client.get(mine, headers=applicant).json()["offer"] is None
    assert client.get(base, headers=worker).status_code == 403
    post(base + "/issue", owner, 1, 403)
    post(base + "/issue", hr, 1, 403)
    post(base + "/issue", admin, 0, 409)
    post(base + "/issue", admin, 1)
    assert client.get(mine, headers=worker).json()["offer"] is None
    assert client.get(mine, headers=applicant).json()["offer"]["terms"] == data["terms"]
    post(mine + "/accept", worker, 2, 404)
    post(mine + "/accept", applicant, 1, 409)
    post(mine + "/accept", applicant, 2)
    post(mine + "/decline", applicant, 2, 409)
    post(base + "/withdraw", admin, 3, 409)
    assert client.get(base, headers=hr).json()["offer"]["status"] == "accepted"
    post(base + "/onboard", hr, 3, 409)
    actions = f"/api/v1/organizations/{org['id']}/ai/actions"
    plan = client.post(
        actions + "/plan",
        headers=owner,
        json={"instruction": "Invite applicant@example.com as employee"},
    ).json()
    token = client.post(
        actions + "/" + plan["id"] + "/confirm",
        headers=owner,
        json={"idempotency_key": "offer-onboarding-01"},
    ).json()["invite_code"]
    assert (
        client.post(
            "/api/v1/invitations/accept", headers=applicant, json={"token": token}
        ).status_code
        == 200
    )
    post(base + "/onboard", hr, 3)
    post(base + "/onboard", hr, 3)
    assert client.get(base, headers=hr).json()["onboarding"] == "active"
    plans = client.get(
        f"/api/v1/organizations/{org['id']}/onboarding", headers=applicant
    ).json()["items"]
    assert len(plans) == 1 and plans[0]["start_date"] == data["starts_on"]
    _, second = _register_and_login(client, "second-offer@example.com")
    _create_candidate_profile(client, second)
    other = _apply(client, org, job, second)
    complete(client, other, hr, members)
    assert client.post(other + "/offer", headers=hr, json=data).status_code == 200
    assert job["headcount"] == 2
    post(other + "/offer/issue", admin, 1)
    _, third = _register_and_login(client, "third-offer@example.com")
    _create_candidate_profile(client, third)
    third_path = _apply(client, org, job, third)
    complete(client, third_path, hr, members)
    assert client.post(third_path + "/offer", headers=hr, json=data).status_code == 200
    post(third_path + "/offer/issue", admin, 1, 409)
    post(other + "/offer/withdraw", admin, 2)
    post(third_path + "/offer/issue", admin, 1)
    reply = "/api/v1/applications/me/" + third_path.split("/")[-1] + "/offer"
    post(reply + "/decline", third, 2)
    assert client.get(reply, headers=third).json()["offer"]["status"] == "declined"
