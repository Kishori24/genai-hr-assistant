from tests.test_jobs import _setup_org_team
from tests.test_organizations import _create_org


def test_helpdesk_scope_versions_and_handoff(client):
    org, owner, admin, hr, worker = _setup_org_team(client)
    other = _create_org(client, owner, "Another organization")
    base = f"/api/v1/organizations/{org['id']}/helpdesk"
    elsewhere = f"/api/v1/organizations/{other['id']}/helpdesk"

    def post(path, auth, body, status=200):
        result = client.post(path, headers=auth, json=body)
        assert result.status_code == status, result.text
        return result.json()

    doc = dict(
        title="Expenses",
        content="Submit receipts.\nReimbursement within two weeks.",
        expected_version=0,
    )
    post(base + "/articles", worker, doc, 403)
    post(base + "/articles", admin, doc, 201)
    title_hits = post(base + "/search", worker, {"text": "Expenses policy"})["matches"]
    assert [hit["excerpt"] for hit in title_hits] == ["Submit receipts."]
    assert not post(elsewhere + "/search", owner, {"text": "Expenses policy"})[
        "matches"
    ]
    post(base + "/articles", hr, doc, 409)
    question = {"text": "How do I submit receipts?"}
    assert not post(elsewhere + "/search", owner, question)["matches"]
    matches = post(base + "/search", worker, question)["matches"]
    assert len(matches) == 1 and matches[0]["line"] == 1 and matches[0]["version"] == 1
    post(
        base + "/articles",
        hr,
        dict(doc, expected_version=1, content="Contact Finance."),
        201,
    )
    assert not post(base + "/search", worker, question)["matches"]
    ticket = post(base + "/requests", worker, question, 201)
    activity = base.replace("/helpdesk", "/activity")
    assert client.get(activity, headers=worker).json()["inbox"] == []
    assert client.get(activity, headers=hr).json()["inbox"][0]["page"] == "HR Helpdesk"
    post(base + "/requests", worker, question, 409)
    suffix = "/requests/" + ticket["id"] + "/answer"
    post(elsewhere + suffix, owner, question, 404)
    post(base + suffix, worker, question, 403)
    assert client.get(base, headers=worker).json()["queue"] == []
    assert (
        client.get(base, headers=hr).json()["queue"][0]["question"] == question["text"]
    )
    post(base + suffix, hr, {"text": "Use the finance portal."})
    post(base + suffix, admin, question, 409)
    assert (
        client.get(base, headers=worker).json()["mine"][0]["answer"]
        == "Use the finance portal."
    )
    assert not client.get(base, headers=admin).json()["queue"]
    feed = client.get(activity, headers=worker)
    assert feed.json()["recent"][0]["text"] == "HR question answered"
    assert "finance portal" not in feed.text
    assert client.get(activity, headers=hr).json() == {"inbox": [], "recent": []}
    assert client.get(elsewhere, headers=worker).status_code == 404


def test_review_windows_and_isolation(client, monkeypatch):
    from datetime import datetime

    from app.routes import helpdesk

    org, owner, admin, hr, worker = _setup_org_team(client)
    other = _create_org(client, owner, "Separate tenant")
    base = f"/api/v1/organizations/{org['id']}/helpdesk"
    clock = datetime(2031, 1, 1)
    monkeypatch.setattr(helpdesk, "utcnow_naive", lambda: clock)

    def post(who, path, status, **data):
        r = client.post(base + path, headers=who, json=data)
        assert r.status_code == status, r.text
        return r.json()

    doc = dict(title="Travel", content="Travel old", expected_version=0)
    post(owner, "/articles", 201, **doc)
    post(admin, "/require-review", 403)
    post(owner, "/require-review", 200)
    doc.update(
        content="Travel new",
        expected_version=1,
        effective_on="2031-01-03",
        expires_on="2031-01-05",
    )
    post(owner, "/articles", 409, **doc)
    post(worker, "/proposals", 403, **doc)
    post(hr, "/proposals", 422, **dict(doc, expires_on="2031-01-03"))

    def proposal():
        return "/proposals/" + post(admin, "/proposals", 201, **doc)["id"]

    first, second = proposal(), proposal()
    assert "Travel new" not in client.get(base, headers=worker).text
    assert (
        client.post(
            base.replace(org["id"], other["id"]) + first + "/approve", headers=owner
        ).status_code
        == 404
    )
    post(admin, first + "/approve", 403)
    post(hr, first + "/approve", 403)
    post(owner, first + "/approve", 200)
    post(owner, first + "/approve", 404)
    post(owner, second + "/approve", 409)
    post(admin, second + "/dismiss", 200)
    for day, expected in [(1, [1]), (3, [2]), (5, [])]:
        clock = datetime(2031, 1, day)
        hits = post(worker, "/search", 200, text="travel")["matches"]
        assert [h["version"] for h in hits] == expected
        assert [
            a["version"] for a in client.get(base, headers=worker).json()["articles"]
        ] == expected
    assert len(client.get(base, headers=owner).json()["history"]) == 2
