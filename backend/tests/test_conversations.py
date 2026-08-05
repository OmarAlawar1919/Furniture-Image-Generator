"""Phase 2 conversation API tests — including strict user isolation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.message import Message, MessageRole, MessageType
from app.repositories import conversation_repository, user_repository
from tests.conftest import auth_header, signup_and_login


def test_create_conversation(client: TestClient):
    _, token = signup_and_login(client, username="conv_creator")
    response = client.post(
        "/api/conversations",
        json={"title": "Living room ideas"},
        headers=auth_header(token),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Living room ideas"
    assert "public_id" in body


def test_list_only_current_users_conversations(client: TestClient):
    _, token_a = signup_and_login(client, username="user_a_list")
    _, token_b = signup_and_login(client, username="user_b_list")

    client.post(
        "/api/conversations",
        json={"title": "A1"},
        headers=auth_header(token_a),
    )
    client.post(
        "/api/conversations",
        json={"title": "B1"},
        headers=auth_header(token_b),
    )
    client.post(
        "/api/conversations",
        json={"title": "A2"},
        headers=auth_header(token_a),
    )

    list_a = client.get("/api/conversations", headers=auth_header(token_a))
    assert list_a.status_code == 200
    titles = {c["title"] for c in list_a.json()}
    assert titles == {"A1", "A2"}
    assert "B1" not in titles


def test_retrieve_own_conversation(client: TestClient):
    _, token = signup_and_login(client, username="owner_get")
    created = client.post(
        "/api/conversations",
        json={"title": "Mine"},
        headers=auth_header(token),
    ).json()
    response = client.get(
        f"/api/conversations/{created['public_id']}",
        headers=auth_header(token),
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Mine"


def test_rename_own_conversation(client: TestClient):
    _, token = signup_and_login(client, username="owner_rename")
    created = client.post(
        "/api/conversations",
        json={"title": "Old"},
        headers=auth_header(token),
    ).json()
    response = client.patch(
        f"/api/conversations/{created['public_id']}",
        json={"title": "New Title"},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New Title"


def test_delete_own_conversation(client: TestClient):
    _, token = signup_and_login(client, username="owner_delete")
    created = client.post(
        "/api/conversations",
        json={"title": "Temp"},
        headers=auth_header(token),
    ).json()
    response = client.delete(
        f"/api/conversations/{created['public_id']}",
        headers=auth_header(token),
    )
    assert response.status_code == 204
    missing = client.get(
        f"/api/conversations/{created['public_id']}",
        headers=auth_header(token),
    )
    assert missing.status_code == 404


def test_user_a_cannot_retrieve_user_b_conversation(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_a_get")
    _, token_b = signup_and_login(client, username="iso_b_get")
    created_b = client.post(
        "/api/conversations",
        json={"title": "B private"},
        headers=auth_header(token_b),
    ).json()
    response = client.get(
        f"/api/conversations/{created_b['public_id']}",
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_user_a_cannot_rename_user_b_conversation(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_a_rename")
    _, token_b = signup_and_login(client, username="iso_b_rename")
    created_b = client.post(
        "/api/conversations",
        json={"title": "B private"},
        headers=auth_header(token_b),
    ).json()
    response = client.patch(
        f"/api/conversations/{created_b['public_id']}",
        json={"title": "Hacked"},
        headers=auth_header(token_a),
    )
    assert response.status_code == 404
    still = client.get(
        f"/api/conversations/{created_b['public_id']}",
        headers=auth_header(token_b),
    )
    assert still.json()["title"] == "B private"


def test_user_a_cannot_delete_user_b_conversation(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_a_del")
    _, token_b = signup_and_login(client, username="iso_b_del")
    created_b = client.post(
        "/api/conversations",
        json={"title": "B private"},
        headers=auth_header(token_b),
    ).json()
    response = client.delete(
        f"/api/conversations/{created_b['public_id']}",
        headers=auth_header(token_a),
    )
    assert response.status_code == 404
    still = client.get(
        f"/api/conversations/{created_b['public_id']}",
        headers=auth_header(token_b),
    )
    assert still.status_code == 200


def test_user_a_cannot_retrieve_user_b_messages(client: TestClient, api_engine):
    _, token_a = signup_and_login(client, username="iso_a_msg")
    _, token_b = signup_and_login(client, username="iso_b_msg")
    created_b = client.post(
        "/api/conversations",
        json={"title": "B chat"},
        headers=auth_header(token_b),
    ).json()

    with Session(bind=api_engine) as db:
        user_b = user_repository.get_user_by_username(db, "iso_b_msg")
        assert user_b is not None
        from uuid import UUID

        conv = conversation_repository.get_user_conversation(
            db,
            conversation_public_id=UUID(created_b["public_id"]),
            user_id=user_b.id,
        )
        assert conv is not None
        conversation_repository.add_message(
            db,
            conversation=conv,
            role="user",
            content="secret furniture plan",
        )
        db.commit()

    response = client.get(
        f"/api/conversations/{created_b['public_id']}/messages",
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_new_chat_preserves_previous_conversations(client: TestClient):
    _, token = signup_and_login(client, username="multi_chat")
    first = client.post(
        "/api/conversations",
        json={"title": "Chat 1"},
        headers=auth_header(token),
    ).json()
    second = client.post(
        "/api/conversations",
        json={"title": "Chat 2"},
        headers=auth_header(token),
    ).json()
    listed = client.get("/api/conversations", headers=auth_header(token)).json()
    ids = {c["public_id"] for c in listed}
    assert first["public_id"] in ids
    assert second["public_id"] in ids
    assert len(listed) == 2


def test_messages_returned_in_chronological_order(client: TestClient, api_engine):
    _, token = signup_and_login(client, username="chrono_user")
    created = client.post(
        "/api/conversations",
        json={"title": "Timeline"},
        headers=auth_header(token),
    ).json()

    with Session(bind=api_engine) as db:
        user = user_repository.get_user_by_username(db, "chrono_user")
        assert user is not None
        from uuid import UUID

        conv = conversation_repository.get_user_conversation(
            db,
            conversation_public_id=UUID(created["public_id"]),
            user_id=user.id,
        )
        assert conv is not None
        base = datetime.now(timezone.utc)
        for i, text in enumerate(["first", "second", "third"]):
            msg = Message(
                conversation_id=conv.id,
                role=MessageRole.USER if i % 2 == 0 else MessageRole.ASSISTANT,
                content=text,
                message_type=MessageType.TEXT,
                created_at=base + timedelta(seconds=i),
            )
            db.add(msg)
        db.commit()

    response = client.get(
        f"/api/conversations/{created['public_id']}/messages",
        headers=auth_header(token),
    )
    assert response.status_code == 200
    contents = [m["content"] for m in response.json()["messages"]]
    assert contents == ["first", "second", "third"]
