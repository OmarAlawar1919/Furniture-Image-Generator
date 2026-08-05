"""Phase 2 authentication API tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import verify_password
from app.db.base import Base
from app.db.models.user import User
from app.repositories import user_repository
from sqlalchemy.orm import Session
from tests.conftest import auth_header, signup_and_login


def test_successful_signup(client: TestClient):
    response = client.post(
        "/api/auth/signup",
        json={
            "username": "Alice",
            "password": "password123",
            "display_name": "Alice Wonder",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["username"] == "alice"
    assert body["display_name"] == "Alice Wonder"
    assert "password" not in body
    assert "password_hash" not in body
    assert body["is_active"] is True


def test_duplicate_username_rejection(client: TestClient):
    client.post(
        "/api/auth/signup",
        json={"username": "bob", "password": "password123"},
    )
    response = client.post(
        "/api/auth/signup",
        json={"username": "Bob", "password": "otherpass1"},
    )
    assert response.status_code == 409


def test_password_is_stored_as_hash(client: TestClient, api_engine):
    client.post(
        "/api/auth/signup",
        json={"username": "hashuser", "password": "password123"},
    )
    with Session(bind=api_engine) as db:
        user = user_repository.get_user_by_username(db, "hashuser")
        assert user is not None
        assert user.password_hash != "password123"
        assert user.password_hash.startswith("$argon2")
        assert verify_password("password123", user.password_hash)


def test_successful_login(client: TestClient):
    client.post(
        "/api/auth/signup",
        json={"username": "loginuser", "password": "password123"},
    )
    response = client.post(
        "/api/auth/login",
        json={"username": "loginuser", "password": "password123"},
    )
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert body["token_type"] == "bearer"


def test_wrong_password_rejection(client: TestClient):
    client.post(
        "/api/auth/signup",
        json={"username": "wrongpw", "password": "password123"},
    )
    response = client.post(
        "/api/auth/login",
        json={"username": "wrongpw", "password": "badpassword"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid username or password"


def test_unknown_username_rejection(client: TestClient):
    response = client.post(
        "/api/auth/login",
        json={"username": "nosuchuser", "password": "password123"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid username or password"


def test_protected_endpoint_without_token(client: TestClient):
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_invalid_jwt(client: TestClient):
    response = client.get(
        "/api/auth/me",
        headers=auth_header("not.a.valid.jwt"),
    )
    assert response.status_code == 401


def test_expired_jwt(client: TestClient):
    _, token = signup_and_login(client, username="expireduser")
    settings = get_settings()
    # Build an explicitly expired token for the same subject
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )
    expired = jwt.encode(
        {
            "sub": payload["sub"],
            "iat": datetime.now(timezone.utc) - timedelta(hours=2),
            "exp": datetime.now(timezone.utc) - timedelta(hours=1),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get("/api/auth/me", headers=auth_header(expired))
    assert response.status_code == 401


def test_me_returns_current_user(client: TestClient):
    user, token = signup_and_login(client, username="meuser", display_name="Me")
    response = client.get("/api/auth/me", headers=auth_header(token))
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "meuser"
    assert body["public_id"] == user["public_id"]
    assert "password_hash" not in body
