from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_fresh_role_scoped_brief(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    other = _create_org(client, owner, "Separate tenant")
    root = f"/api/v1/organizations/{org['id']}"
    path = root + "/operations/brief"

    def counts(headers):
        r = client.get(path, headers=headers)
        assert r.status_code == 200, r.text
        assert "Private" not in r.text
        assert r.json()["checked_at"]
        return {i["page"]: i["count"] for i in r.json()["items"] if i["count"]}

    assert client.get(path).status_code == 401
    assert (
        client.get(path.replace(org["id"], other["id"]), headers=worker).status_code
        == 404
    )
    assert "HR Helpdesk" not in counts(owner)
    result = client.post(
        root + "/helpdesk/requests", headers=worker, json={"text": "Private question"}
    )
    assert result.status_code == 201
    assert counts(hr)["HR Helpdesk"] == 1
    assert "HR Helpdesk" not in counts(worker)
    assert (
        client.post(
            root + "/helpdesk/requests/" + result.json()["id"] + "/answer",
            headers=admin,
            json={"text": "Private answer"},
        ).status_code
        == 200
    )
    assert "HR Helpdesk" not in counts(hr)
