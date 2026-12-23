from datetime import date, timedelta

from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_assignment_review_and_scope(client):
    org, owner, admin, hr, employee = _setup_org_team(client)
    other = _create_org(client, owner, "Second")
    root = f"/api/v1/organizations/{org['id']}/assignments"
    people = client.get(root, headers=hr).json()["people"]
    worker = next(p for p in people if p["name"] == "Eli Employee")
    body = dict(
        employee_id=worker["id"],
        title="Security course",
        kind="learning",
        instructions="Share your certificate reference",
        due=str(date.today() + timedelta(days=7)),
    )
    assert client.post(root, headers=employee, json=body).status_code == 403
    second = root.replace(org["id"], other["id"])
    assert client.post(second, headers=owner, json=body).status_code == 404
    created = client.post(root, headers=hr, json=body)
    assert created.status_code == 201, created.text
    path = root + "/" + created.json()["id"]
    assert client.post(root, headers=hr, json=body).status_code == 409
    assert len(client.get(root, headers=employee).json()["items"]) == 1
    assert not client.get(second, headers=owner).json()["items"]

    def decide(actor, action, revision, code=200):
        r = client.post(
            path,
            headers=actor,
            json=dict(action=action, revision=revision, note="Evidence"),
        )
        assert r.status_code == code, r.text

    decide(admin, "submit", 1, 403)
    decide(employee, "submit", 1)
    decide(employee, "complete", 2, 403)
    decide(hr, "return", 2)
    decide(admin, "complete", 2, 409)
    decide(employee, "submit", 3)
    decide(hr, "complete", 4)
    decide(hr, "cancel", 5, 403)
    item = client.get(root, headers=employee).json()["items"][0]
    assert len(item["history"]) == 5 and item["status"] == "completed"
