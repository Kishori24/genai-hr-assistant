import pytest
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def get_auth_token():
    """Helper to get auth token"""
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "candidate@example.com",
            "full_name": "Candidate User",
            "password": "password123",
        },
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "candidate@example.com", "password": "password123"},
    )
    return response.json()["access_token"]


def test_create_candidate_profile():
    """Test creating candidate profile"""
    token = get_auth_token()

    response = client.post(
        "/api/v1/candidates/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "phone_number": "9876543210",
            "skills": ["Python", "FastAPI", "PostgreSQL"],
            "experience_years": 5,
            "location": "New York",
            "bio": "Experienced developer",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["skills"] == ["Python", "FastAPI", "PostgreSQL"]
    assert data["experience_years"] == 5


def test_get_candidate_profile():
    """Test retrieving candidate profile"""
    token = get_auth_token()

    # Create profile
    create_response = client.post(
        "/api/v1/candidates/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "skills": ["Python"],
            "experience_years": 3,
        },
    )
    candidate_id = create_response.json()["id"]

    # Get profile
    response = client.get(
        f"/api/v1/candidates/profile/{candidate_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["id"] == candidate_id


def test_update_candidate_profile():
    """Test updating candidate profile"""
    token = get_auth_token()

    # Create profile
    create_response = client.post(
        "/api/v1/candidates/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "skills": ["Python"],
            "experience_years": 2,
        },
    )
    candidate_id = create_response.json()["id"]

    # Update profile
    response = client.put(
        f"/api/v1/candidates/profile/{candidate_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "experience_years": 5,
            "skills": ["Python", "Go", "Rust"],
        },
    )
    assert response.status_code == 200
    assert response.json()["experience_years"] == 5


def test_current_user_can_read_and_update_own_profile():
    token = get_auth_token()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/candidates/profile", headers=headers, json={"skills": ["Python"]}
    )
    assert created.status_code == 201
    current = client.get("/api/v1/candidates/profile/me", headers=headers)
    assert current.status_code == 200
    updated = client.put(
        "/api/v1/candidates/profile/me", headers=headers, json={"location": "Toronto"}
    )
    assert updated.status_code == 200
    assert updated.json()["location"] == "Toronto"


def test_profile_endpoints_require_authentication():
    response = client.get("/api/v1/candidates/profile/me")
    assert response.status_code == 401


def test_profiles_are_isolated_between_users():
    first_token = get_auth_token()
    profile = client.post(
        "/api/v1/candidates/profile",
        headers={"Authorization": f"Bearer {first_token}"},
        json={"skills": ["Private skill"]},
    ).json()
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "other@example.com",
            "full_name": "Other User",
            "password": "password123",
        },
    )
    second_token = client.post(
        "/api/v1/auth/login",
        json={
            "email": "other@example.com",
            "password": "password123",
        },
    ).json()["access_token"]
    response = client.get(
        f"/api/v1/candidates/profile/{profile['id']}",
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert response.status_code == 403


def test_update_candidate_rejects_more_than_50_skills_and_preserves_existing():
    token = get_auth_token()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/candidates/profile",
        headers=headers,
        json={"skills": ["Python"], "experience_years": 4},
    )
    assert created.status_code == 201

    too_many = client.put(
        "/api/v1/candidates/profile/me",
        headers=headers,
        json={"skills": [f"skill-{i}" for i in range(51)]},
    )
    assert too_many.status_code == 422

    current = client.get("/api/v1/candidates/profile/me", headers=headers).json()
    assert current["skills"] == ["Python"]
    assert current["experience_years"] == 4


def test_update_candidate_accepts_50_skills():
    token = get_auth_token()
    headers = {"Authorization": f"Bearer {token}"}
    client.post(
        "/api/v1/candidates/profile", headers=headers, json={"skills": ["Python"]}
    )

    skills = [f"skill-{i}" for i in range(50)]
    updated = client.put(
        "/api/v1/candidates/profile/me",
        headers=headers,
        json={"skills": skills},
    )
    assert updated.status_code == 200
    assert updated.json()["skills"] == skills


def test_update_candidate_rejects_explicit_null_and_preserves_omitted():
    token = get_auth_token()
    headers = {"Authorization": f"Bearer {token}"}
    client.post(
        "/api/v1/candidates/profile",
        headers=headers,
        json={"skills": ["Python", "SQL"], "experience_years": 6},
    )

    assert (
        client.put(
            "/api/v1/candidates/profile/me", headers=headers, json={"skills": None}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/candidates/profile/me",
            headers=headers,
            json={"experience_years": None},
        ).status_code
        == 422
    )

    updated = client.put(
        "/api/v1/candidates/profile/me", headers=headers, json={"location": "Berlin"}
    )
    assert updated.status_code == 200
    data = updated.json()
    assert data["location"] == "Berlin"
    assert data["skills"] == ["Python", "SQL"]
    assert data["experience_years"] == 6
