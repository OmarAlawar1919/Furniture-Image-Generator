"""API client unit tests (no Streamlit / no real backend)."""

from __future__ import annotations

import json

import httpx
import pytest

from api_client import ApiClient, ApiError


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    auth = request.headers.get("Authorization", "")

    if path == "/api/auth/login" and request.method == "POST":
        return httpx.Response(
            200, json={"access_token": "tok_abc", "token_type": "bearer"}
        )

    if path == "/api/auth/me":
        if auth != "Bearer tok_abc":
            return httpx.Response(401, json={"detail": "Not authenticated"})
        return httpx.Response(
            200,
            json={
                "public_id": "11111111-1111-1111-1111-111111111111",
                "username": "alice",
                "display_name": "Alice",
                "is_active": True,
                "created_at": "2026-01-01T00:00:00Z",
            },
        )

    if path == "/api/conversations" and request.method == "GET":
        if not auth.startswith("Bearer "):
            return httpx.Response(401, json={"detail": "Not authenticated"})
        return httpx.Response(
            200,
            json=[
                {
                    "public_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                    "title": "Chat 1",
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-02T00:00:00Z",
                }
            ],
        )

    if path == "/api/conversations" and request.method == "POST":
        return httpx.Response(
            201,
            json={
                "public_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "title": "New Chat",
                "created_at": "2026-01-03T00:00:00Z",
                "updated_at": "2026-01-03T00:00:00Z",
            },
        )

    if path.endswith("/messages") and request.method == "GET":
        return httpx.Response(
            200,
            json={
                "conversation_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "messages": [
                    {
                        "public_id": "m1",
                        "role": "user",
                        "content": "hello",
                        "message_type": "text",
                        "image_path": None,
                        "status": None,
                        "ai_classification": None,
                        "created_at": "2026-01-01T00:00:00Z",
                        "image_id": None,
                        "image_url": None,
                    }
                ],
            },
        )

    if path.startswith("/api/assets/"):
        if auth != "Bearer tok_abc":
            return httpx.Response(401, json={"detail": "Not authenticated"})
        return httpx.Response(200, content=b"\x89PNG\r\nfake")

    if path == "/api/auth/signup":
        body = json.loads(request.content.decode())
        if body.get("username") == "taken":
            return httpx.Response(409, json={"detail": "Username is already taken"})
        return httpx.Response(
            201,
            json={
                "public_id": "22222222-2222-2222-2222-222222222222",
                "username": body.get("username"),
                "display_name": body.get("display_name"),
                "is_active": True,
                "created_at": "2026-01-01T00:00:00Z",
            },
        )

    return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture()
def client() -> ApiClient:
    transport = httpx.MockTransport(_handler)
    return ApiClient(
        transport=transport,
        settings=None,
    )


def test_login_token_attached_to_protected_requests(client: ApiClient):
    unauthorized_hits = {"count": 0}

    def on_401():
        unauthorized_hits["count"] += 1

    client.on_unauthorized = on_401
    token = client.login(username="alice", password="password123")
    assert token == "tok_abc"
    assert client.get_token() == "tok_abc"
    me = client.me()
    assert me["username"] == "alice"
    convs = client.list_conversations()
    assert len(convs) == 1
    assert unauthorized_hits["count"] == 0


def test_401_clears_via_callback(client: ApiClient):
    cleared = {"ok": False}

    def on_401():
        cleared["ok"] = True
        client.set_token(None)

    client.on_unauthorized = on_401
    client.set_token("bad_token")
    with pytest.raises(ApiError) as exc:
        client.me()
    assert exc.value.status_code == 401
    assert "session" in exc.value.message.lower()
    assert cleared["ok"] is True
    assert client.get_token() is None


def test_protected_image_bytes_use_auth(client: ApiClient):
    client.set_token("tok_abc")
    data = client.fetch_asset_bytes("/api/assets/cccccccc-cccc-cccc-cccc-cccccccccccc")
    assert data.startswith(b"\x89PNG")


def test_duplicate_username_safe_error(client: ApiClient):
    with pytest.raises(ApiError) as exc:
        client.signup(username="taken", password="password123")
    assert exc.value.status_code == 409
    assert "taken" in exc.value.message.lower()
    assert "Traceback" not in exc.value.message


def test_new_chat_response_shape(client: ApiClient):
    client.set_token("tok_abc")
    created = client.create_conversation()
    assert created["title"] == "New Chat"
    assert "public_id" in created
    # Listing still returns prior chats from mock — frontend merges via list refresh
    listed = client.list_conversations()
    assert any(c["title"] == "Chat 1" for c in listed)


def test_select_chat_loads_messages(client: ApiClient):
    client.set_token("tok_abc")
    payload = client.list_messages("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    assert payload["messages"][0]["content"] == "hello"
