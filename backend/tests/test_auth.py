import pytest
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_register_user():
    """Test user registration"""
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser@example.com",
            "full_name": "Test User",
            "password": "secure_password_123",
            "role": "admin",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "testuser@example.com"
    assert data["full_name"] == "Test User"
    assert data["role"] == "candidate"


def test_register_duplicate_email():
    """Test registration with duplicate email"""
    # First registration
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "duplicate@example.com",
            "full_name": "User 1",
            "password": "password123",
        },
    )

    # Duplicate registration
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "duplicate@example.com",
            "full_name": "User 2",
            "password": "password456",
        },
    )
    assert response.status_code == 400


def test_login_success():
    """Test successful login"""
    # Register first
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "login@example.com",
            "full_name": "Login User",
            "password": "password123",
        },
    )

    # Login
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "login@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_invalid_password():
    """Test login with invalid password"""
    # Register
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "test@example.com",
            "full_name": "Test",
            "password": "correctpass",
        },
    )

    # Login with wrong password
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "test@example.com", "password": "wrongpass"},
    )
    assert response.status_code == 401


def test_logout_revokes_access_token():
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "logout@example.com",
            "full_name": "Logout User",
            "password": "password123",
        },
    )
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "logout@example.com",
            "password": "password123",
        },
    )
    token = login.json()["access_token"]
    logout = client.post(
        "/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}
    )
    assert logout.status_code == 200
    profile = client.get(
        "/api/v1/candidates/profile/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert profile.status_code == 401
