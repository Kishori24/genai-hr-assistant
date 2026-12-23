from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_directory_import(client):
    org, owner, admin, hr, employee = _setup_org_team(client)
    other = _create_org(client, owner, "Separate")
    root = f"/api/v1/organizations/{org['id']}"
    path = root + "/directory-import/"
    source = 'Person,Mail,ID\n"Lee, Kim",Kim@example.com,E1\nPat,pat@example.com,E2'
    batch = dict(
        source=source,
        mapping=dict(full_name="Person", email="Mail", employee_code="ID"),
    )

    def preview(data, actor=owner):
        return client.post(path + "preview", headers=actor, json=data)

    for actor in [hr, employee]:
        assert preview(batch, actor).status_code == 403
    assert preview(dict(source=source)).json()["columns"] == ["Person", "Mail", "ID"]
    assert preview(dict(batch, source=source.replace("E2", "e1"))).status_code == 409
    assert (
        preview(dict(batch, source=source.replace("Pat,", "=Pat,"))).status_code == 422
    )
    result = preview(batch).json()
    assert result.pop("rows")[0]["full_name"] == "Lee, Kim"
    approval = batch | result
    confirm = path + "confirm"
    assert client.post(confirm, headers=admin, json=approval).status_code == 409
    assert (
        client.post(
            confirm.replace(org["id"], other["id"]), headers=owner, json=approval
        ).status_code
        == 409
    )
    changed = dict(approval, source=source.replace("Pat,", "Other,"))
    assert client.post(confirm, headers=owner, json=changed).status_code == 409
    assert client.post(confirm, headers=owner, json=approval).json() == {"created": 2}
    assert client.post(confirm, headers=owner, json=approval).status_code == 409
    assert preview(batch).status_code == 409
    assert "kim@example.com" in client.get(root + "/employees", headers=owner).text
    assert (
        "kim@example.com"
        not in client.get(
            root.replace(org["id"], other["id"]) + "/employees", headers=owner
        ).text
    )
