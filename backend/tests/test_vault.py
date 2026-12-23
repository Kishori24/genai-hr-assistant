"""Secure server-side HR document vault tests: magic bytes, SHA-256, visibility RBAC, traversal safety, and migration."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from app.models.organization import AuditLog
from tests.test_applications import _test_session
from tests.test_jobs import _setup_org_team
from tests.test_organizations import _invite_and_accept


def test_vault_upload_visibility_integrity_and_security(client, tmp_path, monkeypatch):
    vault_dir = tmp_path / "vault"
    monkeypatch.setenv("DOCUMENT_VAULT_DIR", str(vault_dir))
    org, owner, admin, hr, worker = _setup_org_team(client)
    peer, _, _ = _invite_and_accept(
        client, owner, org["id"], "peer.vault@example.com", "Pat Peer", "employee"
    )
    other_org = client.post(
        "/api/v1/organizations",
        headers=owner,
        json={"name": "Other Vault Co", "industry": "HR"},
    ).json()
    root = f"/api/v1/organizations/{org['id']}/documents"

    # Find worker employee id
    people = {p["name"]: p["id"] for p in client.get(root, headers=hr).json()["people"]}
    eli_id = people["Eli Employee"]

    # Employee CANNOT upload (403).
    assert (
        client.post(
            root,
            headers=worker,
            data={
                "title": "Sneaky file",
                "category": "other",
                "visibility": "all_employees",
            },
            files={"file": ("note.txt", b"hello", "text/plain")},
        ).status_code
        == 403
    )

    # Reject mismatched magic bytes (.pdf containing plain text -> 415).
    assert (
        client.post(
            root,
            headers=hr,
            data={
                "title": "Fake PDF",
                "category": "policy",
                "visibility": "all_employees",
            },
            files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
        ).status_code
        == 415
    )

    # Reject disallowed executable extension (.exe -> 415).
    assert (
        client.post(
            root,
            headers=hr,
            data={"title": "Bad ext", "category": "other", "visibility": "hr_only"},
            files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
        ).status_code
        == 415
    )

    # Upload valid PDF for all_employees (with path-traversal filename sanitized).
    pdf_bytes = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"
    pub = client.post(
        root,
        headers=hr,
        data={
            "title": "Employee Handbook 2027",
            "category": "policy",
            "visibility": "all_employees",
        },
        files={"file": ("../../handbook.pdf", pdf_bytes, "application/pdf")},
    )
    assert pub.status_code == 201, pub.text
    pub_doc = pub.json()
    assert pub_doc["original_filename"] == "handbook.pdf"
    assert pub_doc["sha256_hash"] == hashlib.sha256(pdf_bytes).hexdigest()

    # Upload hr_only doc.
    hr_only = client.post(
        root,
        headers=hr,
        data={
            "title": "Executive Audit Report",
            "category": "other",
            "visibility": "hr_only",
        },
        files={"file": ("audit.txt", b"internal audit notes", "text/plain")},
    ).json()

    # Upload employee_self doc for Eli (requires owner_employee_id).
    assert (
        client.post(
            root,
            headers=hr,
            data={
                "title": "Missing Owner",
                "category": "offer_letter",
                "visibility": "employee_self",
            },
            files={"file": ("offer.txt", b"offer letter", "text/plain")},
        ).status_code
        == 422
    )
    self_doc = client.post(
        root,
        headers=hr,
        data={
            "title": "Eli Offer Letter",
            "category": "offer_letter",
            "visibility": "employee_self",
            "owner_employee_id": eli_id,
        },
        files={"file": ("eli_offer.txt", b"Welcome Eli!", "text/plain")},
    ).json()

    # Visibility matrix check:
    hr_ids = {d["id"] for d in client.get(root, headers=hr).json()["items"]}
    eli_ids = {d["id"] for d in client.get(root, headers=worker).json()["items"]}
    peer_ids = {d["id"] for d in client.get(root, headers=peer).json()["items"]}
    assert {pub_doc["id"], hr_only["id"], self_doc["id"]}.issubset(hr_ids)
    assert (
        pub_doc["id"] in eli_ids
        and self_doc["id"] in eli_ids
        and hr_only["id"] not in eli_ids
    )
    assert (
        pub_doc["id"] in peer_ids
        and self_doc["id"] not in peer_ids
        and hr_only["id"] not in peer_ids
    )

    # Download verifies SHA-256 and sets nosniff + no-store.
    dl = client.get(f"{root}/{pub_doc['id']}/download", headers=peer)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.headers["cache-control"] == "no-store"
    assert dl.headers["x-document-sha256"] == pub_doc["sha256_hash"]

    # Unauthorized & cross-tenant downloads return 404.
    assert (
        client.get(f"{root}/{self_doc['id']}/download", headers=peer).status_code == 404
    )
    assert (
        client.get(f"{root}/{hr_only['id']}/download", headers=worker).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{other_org['id']}/documents/{pub_doc['id']}/download",
            headers=owner,
        ).status_code
        == 404
    )

    # Audit log sanitized (no file content or storage path).
    with _test_session() as db:
        logs = [
            l
            for l in db.query(AuditLog).all()
            if (l.action or "").startswith("document.")
        ]
        assert len(logs) >= 4
        for log in logs:
            assert "Welcome Eli" not in str(log.metadata_json) and str(
                vault_dir
            ) not in str(log.metadata_json)

    # Employee cannot delete (403); HR deletes and removes payload file.
    assert client.delete(f"{root}/{self_doc['id']}", headers=worker).status_code == 403
    assert client.delete(f"{root}/{self_doc['id']}", headers=hr).status_code == 204
    assert (
        client.get(f"{root}/{self_doc['id']}/download", headers=hr).status_code == 404
    )


def test_database_document_lifecycle(client, monkeypatch):
    monkeypatch.delenv("DOCUMENT_VAULT_DIR", raising=False)
    org, owner, _, hr, employee = _setup_org_team(client)
    root = f"/api/v1/organizations/{org['id']}/documents"
    created = client.post(
        root,
        headers=hr,
        data={"title": "Private guide", "category": "other", "visibility": "hr_only"},
        files={"file": ("guide.txt", b"Synthetic data", "text/plain")},
    )
    assert created.status_code == 201, created.text
    path = root + "/" + created.json()["id"]
    assert client.get(path + "/download", headers=employee).status_code == 404
    assert client.get(path + "/download", headers=owner).content == b"Synthetic data"
    assert "Synthetic data" not in client.get(root, headers=owner).text
    assert client.delete(path, headers=owner).status_code == 204
    assert client.get(path + "/download", headers=hr).status_code == 404


def test_vault_migration_roundtrip(tmp_path):
    db_path = tmp_path / "vault_mig.db"
    url = f"sqlite:///{db_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "6d14c5d6e7f8"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "7e25d6e7f8a9"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "6d14c5d6e7f8"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = sa.create_engine(url)
    assert "hr_documents" not in sa.inspect(engine).get_table_names()
    engine.dispose()
