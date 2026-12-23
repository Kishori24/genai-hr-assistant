from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_payroll_private_review_and_corrections(client):
    org, owner, admin, hr, employee = _setup_org_team(client)
    other = _create_org(client, owner, "Second")
    root = f"/api/v1/organizations/{org['id']}"
    settings = dict(
        revision=0,
        headquarters="HQ",
        offices=[],
        countries=["India"],
        timezone="Asia/Kolkata",
        currency="INR",
        fiscal_start_month=4,
        working_days=[0, 1, 2, 3, 4],
        opens="09:00",
        closes="18:00",
    )
    assert client.post(root + "/setup", headers=owner, json=settings).status_code == 200
    url = root + "/payroll"

    def read(actor):
        return client.get(url, headers=actor).json()

    worker = next(p for p in read(hr)["people"] if p["name"] == "Eli Employee")
    data = dict(
        employee_id=worker["id"],
        period="2030-05",
        currency="INR",
        base="100.10",
        additions="0.20",
        deductions="0.01",
        revision=0,
    )
    assert client.post(url, headers=employee, json=data).status_code == 403
    assert (
        client.post(url, headers=hr, json=dict(data, deductions="200")).status_code
        == 422
    )
    created = client.post(url, headers=owner, json=data)
    assert created.status_code == 200, created.text
    assert client.post(url, headers=hr, json=data).status_code == 409
    assert read(employee)["items"] == []
    path = url + "/" + created.json()["id"]
    decision = dict(action="publish", reason="Checked against register", revision=1)
    assert client.post(path, headers=owner, json=decision).status_code == 403
    assert (
        client.post(
            path.replace(org["id"], other["id"]), headers=owner, json=decision
        ).status_code
        == 404
    )
    assert client.post(path, headers=admin, json=decision).status_code == 200
    assert read(employee)["items"][0]["values"]["net"] == "100.29"
    dispute = dict(action="dispute", reason="Missing allowance", revision=2)
    assert client.post(path, headers=employee, json=dispute).status_code == 200
    assert (
        client.post(
            url, headers=hr, json=dict(data, additions="3.20", revision=3)
        ).status_code
        == 200
    )
    assert read(employee)["items"][0]["values"]["net"] == "100.29"
    assert client.post(path, headers=admin, json=decision).status_code == 409
    assert (
        client.post(path, headers=admin, json=dict(decision, revision=4)).status_code
        == 200
    )
    assert read(employee)["items"][0]["values"]["net"] == "103.29"
