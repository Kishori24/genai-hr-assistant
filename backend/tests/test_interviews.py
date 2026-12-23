from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def register_and_login(email: str):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Interview User",
            "password": "password123",
        },
    )
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "password123",
        },
    )
    return response.json()["access_token"]


def test_interviews_require_authentication():
    response = client.post(
        "/api/v1/interviews/create",
        json={
            "candidate_id": "00000000-0000-0000-0000-000000000001",
            "job_position": "Recruiter",
        },
    )
    assert response.status_code == 401


def test_interview_creation_uses_current_model_and_is_owner_scoped():
    token = register_and_login("interview-owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    candidate = client.post(
        "/api/v1/candidates/profile", headers=headers, json={}
    ).json()
    created = client.post(
        "/api/v1/interviews/create",
        headers=headers,
        json={
            "candidate_id": candidate["id"],
            "job_position": "Recruiter",
            "interview_type": "mixed",
        },
    )
    assert created.status_code == 201
    interview_id = created.json()["id"]
    assert (
        client.get(f"/api/v1/interviews/{interview_id}", headers=headers).status_code
        == 200
    )

    other_token = register_and_login("other-interview-user@example.com")
    private = client.get(
        f"/api/v1/interviews/{interview_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert private.status_code == 404
