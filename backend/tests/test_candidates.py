import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def get_auth_token():
    """Helper to get auth token"""
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "candidate@example.com",
            "full_name": "Candidate User",
            "password": "password123",
        }
    )
    
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "candidate@example.com",
            "password": "password123"
        }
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
        }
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
        }
    )
    candidate_id = create_response.json()["id"]
    
    # Get profile
    response = client.get(f"/api/v1/candidates/profile/{candidate_id}")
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
        }
    )
    candidate_id = create_response.json()["id"]
    
    # Update profile
    response = client.put(
        f"/api/v1/candidates/profile/{candidate_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "experience_years": 5,
            "skills": ["Python", "Go", "Rust"],
        }
    )
    assert response.status_code == 200
    assert response.json()["experience_years"] == 5
