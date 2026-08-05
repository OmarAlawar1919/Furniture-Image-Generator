"""Streamlit session helpers — temporary UI state only.

FastAPI/DB remain the source of truth for conversations and messages.
"""

from __future__ import annotations

from typing import Any, Optional

import streamlit as st

from api_client import ApiClient, PENDING_STATUSES

# Session keys
KEY_TOKEN = "access_token"
KEY_USER = "current_user"
KEY_PAGE = "page"
KEY_CONVERSATIONS = "conversations"
KEY_ACTIVE_CONVERSATION_ID = "active_conversation_id"
KEY_MESSAGES = "messages"
KEY_ERROR = "ui_error"
KEY_INFO = "ui_info"
KEY_PENDING_STATUS = "pending_status"
KEY_IMAGE_CACHE = "image_cache"  # asset_id -> bytes (session-only display cache)
KEY_UPLOAD = "pending_upload"
KEY_SESSION_EXPIRED = "session_expired_notice"


def init_session_state() -> None:
    defaults: dict[str, Any] = {
        KEY_TOKEN: None,
        KEY_USER: None,
        KEY_PAGE: "login",
        KEY_CONVERSATIONS: [],
        KEY_ACTIVE_CONVERSATION_ID: None,
        KEY_MESSAGES: [],
        KEY_ERROR: None,
        KEY_INFO: None,
        KEY_PENDING_STATUS: None,
        KEY_IMAGE_CACHE: {},
        KEY_UPLOAD: None,
        KEY_SESSION_EXPIRED: False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def is_authenticated() -> bool:
    return bool(st.session_state.get(KEY_TOKEN))


def get_client() -> ApiClient:
    """Return a process-cached API client bound to the current token."""
    if "_api_client" not in st.session_state:
        st.session_state["_api_client"] = ApiClient(on_unauthorized=_handle_unauthorized)
    client: ApiClient = st.session_state["_api_client"]
    client.set_token(st.session_state.get(KEY_TOKEN))
    client.on_unauthorized = _handle_unauthorized
    return client


def _handle_unauthorized() -> None:
    """Clear auth state when FastAPI returns 401 (do not log the token)."""
    clear_auth_state(session_expired=True)


def clear_auth_state(*, session_expired: bool = False) -> None:
    """Logout / session expiry — wipe sensitive UI state."""
    st.session_state[KEY_TOKEN] = None
    st.session_state[KEY_USER] = None
    st.session_state[KEY_CONVERSATIONS] = []
    st.session_state[KEY_ACTIVE_CONVERSATION_ID] = None
    st.session_state[KEY_MESSAGES] = []
    st.session_state[KEY_PENDING_STATUS] = None
    st.session_state[KEY_IMAGE_CACHE] = {}
    st.session_state[KEY_UPLOAD] = None
    st.session_state[KEY_ERROR] = None
    st.session_state[KEY_PAGE] = "login"
    st.session_state[KEY_SESSION_EXPIRED] = session_expired
    if "_api_client" in st.session_state:
        client: ApiClient = st.session_state["_api_client"]
        client.set_token(None)


def set_error(message: Optional[str]) -> None:
    st.session_state[KEY_ERROR] = message


def set_info(message: Optional[str]) -> None:
    st.session_state[KEY_INFO] = message


def consume_flash() -> tuple[Optional[str], Optional[str]]:
    err = st.session_state.get(KEY_ERROR)
    info = st.session_state.get(KEY_INFO)
    st.session_state[KEY_ERROR] = None
    st.session_state[KEY_INFO] = None
    return err, info


def set_authenticated(token: str, user: dict[str, Any]) -> None:
    st.session_state[KEY_TOKEN] = token
    st.session_state[KEY_USER] = user
    st.session_state[KEY_PAGE] = "chat"
    st.session_state[KEY_SESSION_EXPIRED] = False
    get_client().set_token(token)


def cache_image(asset_id: str, data: bytes) -> None:
    cache = st.session_state.setdefault(KEY_IMAGE_CACHE, {})
    cache[asset_id] = data


def get_cached_image(asset_id: str) -> Optional[bytes]:
    return st.session_state.get(KEY_IMAGE_CACHE, {}).get(asset_id)


def update_pending_from_messages(messages: list[dict[str, Any]]) -> None:
    """Derive pending UI hint from the last assistant message status (DB is source of truth)."""
    pending = None
    for message in reversed(messages):
        if message.get("role") != "assistant":
            continue
        status = message.get("status")
        if status in PENDING_STATUSES:
            pending = status
        break
    st.session_state[KEY_PENDING_STATUS] = pending


def should_use_follow_up() -> bool:
    return st.session_state.get(KEY_PENDING_STATUS) in PENDING_STATUSES
