import hashlib
import secrets
import time
import uuid

from config import settings
from tests.test_applications import _publish_job
from tests.test_job_interviews import SCORECARD, _shortlist, _slot, _started

AUTH = "/api/v1/auth"
ORG = "/api/v1/organizations"


def setup(client, monkeypatch, email, org="Synthetic team", token=None):
    code = token or secrets.token_urlsafe(32)
    if not token:
        monkeypatch.setattr(
            settings,
            "ORG_SETUP_DIGEST",
            hashlib.sha256(f"{email}\n{org}\n{code}".encode()).hexdigest(),
        )
        monkeypatch.setattr(settings, "ORG_SETUP_EXPIRES", int(time.time()) + 60)
    data = dict(email=email, password=secrets.token_hex(16))
    response = client.post(
        AUTH + "/register",
        json=dict(
            **data,
            full_name="Synthetic operator",
            role="admin",
            invitation=code,
            organization_name=None if token else org,
        ),
    )
    assert response.status_code == 201, response.text
    login = client.post(AUTH + "/login", json=data).json()
    headers = {"Authorization": "Bearer " + login["access_token"]}
    return client.get(ORG, headers=headers).json()[0], headers, login["user"]["id"]


def test_internal_gate_and_tracking(client, monkeypatch):
    data = dict(
        email="outside@example.org",
        password=secrets.token_hex(16),
        full_name="Visitor",
        role="admin",
    )
    assert client.post(AUTH + "/register", json=data).status_code == 403
    assert (
        client.post(
            AUTH + "/register",
            json=dict(**data, invitation="x" * 42, organization_name="Fake"),
        ).status_code
        == 403
    )
    org, owner, uid = setup(client, monkeypatch, "owner@example.org")
    _, outsider, _ = setup(client, monkeypatch, "other@example.org", "Other team")
    base = ORG + "/" + org["id"]

    def join(role):
        email = role + "@example.org"
        plan = client.post(
            base + "/ai/actions/plan",
            headers=owner,
            json={"instruction": f"Invite {email} as {role}"},
        ).json()
        code = client.post(
            base + "/ai/actions/" + plan["id"] + "/confirm",
            headers=owner,
            json={"idempotency_key": str(uuid.uuid4())},
        ).json()["invite_code"]
        assert (
            client.post(
                AUTH + "/register", json=dict(**data, invitation=code)
            ).status_code
            == 403
        )
        member, headers, mid = setup(client, monkeypatch, email, token=code)
        assert member["role"] == role
        return headers, mid

    hr, mid = join("hr")
    employee, _ = join("employee")
    path = base + "/talent"
    assert client.get("/api/v1/candidates/profile/me", headers=owner).status_code == 410
    assert client.get("/api/v1/applications/me", headers=owner).status_code == 410
    for denied in (employee, outsider):
        assert client.get(path + "/pipeline", headers=denied).status_code in (403, 404)
    assert client.get(path + "/identity", headers=employee).json()["role"] == "employee"
    contact = {"contact_revision": 0, "phone": "+1 555 0100", "photo": ""}
    assert (
        client.put(
            path + "/identity", headers=employee, json=dict(**contact, role="admin")
        ).status_code
        == 422
    )
    assert (
        client.put(path + "/identity", headers=employee, json=contact).status_code
        == 200
    )
    assert (
        client.put(path + "/identity", headers=employee, json=contact).status_code
        == 409
    )
    assert (
        client.get(path + "/identity", headers=employee).json()["phone"]
        == contact["phone"]
    )
    job = _publish_job(client, org["id"], owner, hr, skills=["Python", "SQL"])
    entry = dict(
        job_id=job["id"],
        revision=job["revision"],
        name="Synthetic Applicant",
        email="applicant@example.org",
        skills=["SQL"],
        years=3,
        consent=True,
    )
    for denied in (employee, outsider):
        assert client.post(
            path + "/applications", headers=denied, json={"entries": [entry]}
        ).status_code in (403, 404)
    r = client.post(path + "/applications", headers=hr, json={"entries": [entry]})
    assert r.status_code == 201, r.text
    assert (
        client.post(
            path + "/applications", headers=hr, json={"entries": [entry]}
        ).status_code
        == 409
    )
    from app.services.llm_service import llm_service

    async def quote(*args, **kwargs):
        return {
            "evidence": [
                {"category": "skill", "quote": "SQL queries"},
                {"category": "skill", "quote": "Invented credential"},
            ]
        }

    monkeypatch.setattr(llm_service, "is_configured", lambda: True)
    monkeypatch.setattr(llm_service, "complete_json", quote)
    endpoint = path + "/applications/" + r.json()["ids"][0] + "/evidence"
    data = dict(
        text="Designed SQL queries for a synthetic demonstration.", consent=True
    )
    assert client.post(endpoint, headers=employee, json=data).status_code == 403
    assert client.post(endpoint, headers=hr, json=data).json()["evidence"] == [
        {"category": "skill", "quote": "SQL queries"}
    ]
    url = _shortlist(client, base + "/applications/" + r.json()["ids"][0], hr)
    assert client.get(url.removesuffix("/interviews"), headers=hr).json()[
        "can_manage_interviews"
    ]
    assert client.get(path + "/brief", headers=hr).status_code == 200
    slot = client.post(url, headers=hr, json=_slot(mid))
    assert slot.status_code == 201, slot.text
    _started(slot.json())
    result = client.post(
        url + "/" + slot.json()["id"] + "/complete",
        headers=hr,
        json=dict(expected_revision=1, scorecard=SCORECARD),
    )
    assert result.status_code == 200, result.text
    report = client.get(path + "/pipeline", headers=hr).json()
    assert report["metrics"]["Completed rounds"] == 1
    a = report["applications"][0]
    assert a["alignment"]["coverage"] == 50
    assert a["rounds"][0]["score"] == 80
    assert a["status"] == "shortlist_review"

    offer = url.removesuffix("/interviews") + "/offer"
    from datetime import date, timedelta

    terms = dict(
        expected_revision=0,
        terms="Synthetic demonstration terms for this test only",
        starts_on=str(date.today() + timedelta(days=10)),
        respond_by=str(date.today() + timedelta(days=4)),
    )
    assert client.post(offer, headers=hr, json=terms).status_code == 200
    assert (
        client.post(
            offer + "/issue", headers=owner, json=dict(expected_revision=1)
        ).status_code
        == 200
    )
    link = client.post(
        offer + "/response-link", headers=owner, json=dict(expected_revision=2)
    ).json()["token"]
    assert (
        client.get(ORG, headers={"Authorization": "Bearer " + link}).status_code == 401
    )
    response = "/api/v1/offer-response"
    assert client.post(response, json={"token": link}).json()["terms"] == terms["terms"]
    answer = dict(token=link, decision="accept")
    assert client.post(response, json=answer).json()["status"] == "accepted"
    assert client.post(response, json=answer).status_code == 409
    assert (
        client.post(
            base + "/jobs/" + job["id"] + "/close",
            headers=owner,
            json={"expected_revision": job["revision"]},
        ).status_code
        == 200
    )
    assert (
        client.get(path + "/pipeline", headers=hr).json()["applications"][0][
            "alignment"
        ]["coverage"]
        == 50
    )
    assert (
        client.post(endpoint, headers=hr, json=data).json()["revision"]
        == job["revision"]
    )


def test_revoked_membership_invalidates_session(client, monkeypatch):
    from app.models import OrganizationMembership
    from tests.test_applications import _test_session

    org, owner, uid = setup(client, monkeypatch, "owner@example.org")
    assert client.get(AUTH + "/me", headers=owner).status_code == 200
    with _test_session() as db:
        db.query(OrganizationMembership).filter_by(user_id=uuid.UUID(uid)).update(
            {"status": "inactive"}
        )
        db.commit()
    for url in (AUTH + "/me", ORG, ORG + "/" + org["id"] + "/talent/pipeline"):
        assert client.get(url, headers=owner).status_code == 403


def test_tool_event_accepts_empty_groq_args():
    import pytest
    from app.routes.workspace import _tool_event

    for raw in ("", "   ", "null", "{}", " {} "):
        assert _tool_event("operations_brief", raw) == {"tool": "operations_brief"}
    for bad_name, bad_args in (
        ("delete_all", "{}"),
        ("operations_brief", '{"extra": 1}'),
        ("operations_brief", "[]"),
    ):
        with pytest.raises(ValueError):
            _tool_event(bad_name, bad_args)


def _minimal_pdf_bytes(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def test_extract_resume_pdf_security_and_text(client, monkeypatch):
    org, owner, _ = setup(client, monkeypatch, "pdf-owner@example.org")
    url = f"{ORG}/{org['id']}/talent/extract-pdf"

    # Non-PDF extension rejected (415)
    bad_ext = client.post(
        url, headers=owner, files={"file": ("resume.txt", b"hello", "text/plain")}
    )
    assert bad_ext.status_code == 415

    # Fake PDF magic bytes rejected (415)
    bad_magic = client.post(
        url,
        headers=owner,
        files={"file": ("resume.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert bad_magic.status_code == 415

    # Real synthetic PDF extracted cleanly in memory with hardened headers
    pdf = _minimal_pdf_bytes("Java Spring Boot SQL developer 4 years experience")
    ok = client.post(
        url, headers=owner, files={"file": ("resume.pdf", pdf, "application/pdf")}
    )
    assert ok.status_code == 200, ok.text
    assert ok.headers["cache-control"] == "no-store"
    assert ok.headers["x-content-type-options"] == "nosniff"
    data = ok.json()
    assert data["pages"] == 1
    assert data["truncated"] is False
    assert "Java Spring Boot SQL" in data["text"]
    assert "4 years experience" in data["text"]

    # Non-staff employee forbidden (403)
    _, outsider, _ = setup(client, monkeypatch, "other-pdf@example.org")
    assert client.post(
        url, headers=outsider, files={"file": ("cv.pdf", pdf)}
    ).status_code in (403, 404)
    actions = f"{ORG}/{org['id']}/ai/actions"
    plan = client.post(
        actions + "/plan",
        headers=owner,
        json={"instruction": "Invite pdf-emp@example.org as employee"},
    )
    assert plan.status_code == 201
    inv = client.post(
        actions + "/" + plan.json()["id"] + "/confirm",
        headers=owner,
        json={"idempotency_key": str(uuid.uuid4())},
    )
    assert inv.status_code == 200
    _, emp, _ = setup(
        client, monkeypatch, "pdf-emp@example.org", token=inv.json()["invite_code"]
    )
    denied = client.post(
        url, headers=emp, files={"file": ("resume.pdf", pdf, "application/pdf")}
    )
    assert denied.status_code == 403
