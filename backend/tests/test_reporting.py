from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_reporting_integrity(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    base = f"/api/v1/organizations/{org['id']}/reporting"
    other = _create_org(client, owner, "Remote division")
    other_path = f"/api/v1/organizations/{other['id']}/reporting"
    outsider = client.get(other_path, headers=owner).json()["people"][0]["id"]

    def chart():
        return client.get(base, headers=worker).json()

    people = {r["name"]: r["id"] for r in chart()["people"]}
    a, b, c = people["Olivia Owner"], people["Hannah HR"], people["Eli Employee"]

    def assign(user, employee, manager, previous=None):
        return client.post(
            base + "/" + employee,
            headers=user,
            json={"manager_id": manager, "expected_manager_id": previous},
        ).status_code

    assert not chart()["editable"]
    assert client.get(other_path, headers=worker).status_code == 404
    assert assign(worker, c, a) == 403
    assert assign(hr, c, outsider) == 404
    assert assign(hr, c, c) == 409
    assert assign(admin, c, b) == 200
    assert assign(owner, b, a) == 200
    assert assign(owner, a, c) == 409
    assert assign(owner, c, a) == 409
    assert assign(owner, c, None, b) == 200
    assert assign(hr, c, b) == 200
    response = client.patch(
        f"/api/v1/organizations/{org['id']}/employees/{b}",
        headers=owner,
        json={"status": "inactive"},
    )
    assert response.status_code == 200, response.text
    assert all(row["manager_id"] is None for row in chart()["people"])
