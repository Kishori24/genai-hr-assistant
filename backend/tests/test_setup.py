from datetime import date

from app.routes import leave
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_professional_profile_is_personal_and_tenant_scoped(client):
    org, owner, admin, hr, employee = _setup_org_team(client)
    second = _create_org(client, owner, "Different tenant")
    path = f"/api/v1/organizations/{org['id']}/setup/hr-profile"
    data = dict(
        revision=0,
        designation="HR partner",
        specialty="Learning",
        region="EMEA",
        experience_years=4,
        responsibilities="Coordinate training",
    )
    assert client.put(path, headers=employee, json=data).status_code == 403
    assert (
        client.put(path, headers=hr, json=dict(data, role="admin")).status_code == 422
    )
    for actor in (hr, owner):
        assert client.put(path, headers=actor, json=data).json() == dict(
            data, revision=1
        )
        assert client.put(path, headers=actor, json=data).status_code == 409
        assert client.get(path, headers=actor).json() == dict(data, revision=1)
    assert client.get(path, headers=admin).json() == {"revision": 0}
    assert client.get(path.replace(org["id"], second["id"]), headers=owner).json() == {
        "revision": 0
    }


def test_setup_revision_and_working_week(client, monkeypatch):
    monkeypatch.setattr(leave, "today", lambda: date(2030, 1, 1))
    org, owner, admin, hr, employee = _setup_org_team(client)
    other = _create_org(client, owner, "Separate")
    root = f"/api/v1/organizations/{org['id']}"
    path = root + "/setup"
    settings = dict(
        revision=0,
        headquarters="Synthetic HQ",
        offices=["Lab"],
        countries=["India"],
        timezone="Asia/Kolkata",
        currency="INR",
        fiscal_start_month=4,
        working_days=[6, 0, 1, 2, 3],
        opens="09:00",
        closes="18:00",
    )
    for actor in (employee, hr):
        assert client.get(path, headers=actor).status_code == 403
        assert client.post(path, headers=actor, json=settings).status_code == 403
    for invalid in (
        {"timezone": "bad/zone"},
        {"closes": "08:30"},
        {"working_days": [0, 0]},
        {"token": "x"},
    ):
        assert (
            client.post(path, headers=owner, json=settings | invalid).status_code == 422
        )
    assert client.post(path, headers=admin, json=settings).json()["revision"] == 1
    assert client.post(path, headers=owner, json=settings).status_code == 409
    assert client.get(path.replace(org["id"], other["id"]), headers=owner).json() == {
        "revision": 0
    }
    assert (
        client.get(path.replace(org["id"], other["id"]), headers=admin).status_code
        == 404
    )
    policy = dict(year=2030, expected_revision=0, holidays=[], allowance=10)
    assert (
        client.post(
            root + "/leave/policy",
            headers=owner,
            json=dict(policy, expected_working_days=[0, 1, 2, 3, 4]),
        ).status_code
        == 409
    )
    assert (
        client.post(root + "/leave/policy", headers=owner, json=policy).status_code
        == 200
    )
    assert (
        client.post(
            path, headers=owner, json=dict(settings, revision=1, working_days=[0])
        ).status_code
        == 200
    )

    def preview(day):
        return client.post(
            root + "/leave/preview", headers=employee, json={"prompt": "leave " + day}
        )

    assert preview("2030-01-06").json()["days"] == 1
    assert preview("2030-01-04").status_code == 422
