"""Session manager logic tests (no Streamlit runtime dependency beyond import stubs)."""

from __future__ import annotations

import types

import pytest


class _FakeSession(dict):
    def get(self, key, default=None):  # noqa: ANN001
        return super().get(key, default)

    def setdefault(self, key, default=None):  # noqa: ANN001
        return super().setdefault(key, default)


@pytest.fixture()
def fake_st(monkeypatch):
    """Provide a minimal streamlit.session_state stand-in before importing session_manager."""
    fake = types.SimpleNamespace(session_state=_FakeSession())
    import sys

    sys.modules["streamlit"] = fake  # type: ignore
    # Fresh import
    import importlib

    if "session_manager" in sys.modules:
        del sys.modules["session_manager"]
    import session_manager as sm

    sm.init_session_state()
    yield sm, fake
    if "session_manager" in sys.modules:
        del sys.modules["session_manager"]
    if "streamlit" in sys.modules:
        del sys.modules["streamlit"]


def test_logout_clears_sensitive_state(fake_st):
    sm, fake = fake_st
    fake.session_state["access_token"] = "secret-token"
    fake.session_state["current_user"] = {"username": "alice"}
    fake.session_state["active_conversation_id"] = "cid"
    fake.session_state["messages"] = [{"role": "user", "content": "hi"}]
    fake.session_state["image_cache"] = {"a": b"123"}
    fake.session_state["pending_status"] = "awaiting_edit"
    fake.session_state["conversations"] = [{"public_id": "cid"}]

    sm.clear_auth_state(session_expired=False)

    assert fake.session_state["access_token"] is None
    assert fake.session_state["current_user"] is None
    assert fake.session_state["active_conversation_id"] is None
    assert fake.session_state["messages"] == []
    assert fake.session_state["image_cache"] == {}
    assert fake.session_state["pending_status"] is None
    assert fake.session_state["conversations"] == []
    assert fake.session_state["page"] == "login"


def test_401_handler_clears_session(fake_st):
    sm, fake = fake_st
    fake.session_state["access_token"] = "tok"
    fake.session_state["messages"] = [{"x": 1}]
    sm._handle_unauthorized()
    assert fake.session_state["access_token"] is None
    assert fake.session_state["session_expired_notice"] is True
    assert fake.session_state["messages"] == []


def test_pending_status_from_messages(fake_st):
    sm, fake = fake_st
    messages = [
        {"role": "user", "content": "hi", "status": None},
        {
            "role": "assistant",
            "content": "Need details",
            "status": "awaiting_user_decision",
        },
    ]
    sm.update_pending_from_messages(messages)
    assert fake.session_state["pending_status"] == "awaiting_user_decision"
    assert sm.should_use_follow_up() is True
