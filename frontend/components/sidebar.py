"""Sidebar: New Chat, history, rename/delete, user info, logout."""

from __future__ import annotations

import streamlit as st

from api_client import ApiError
from session_manager import (
    clear_auth_state,
    get_client,
    set_error,
    update_pending_from_messages,
)


def _load_messages(conversation_id: str) -> None:
    client = get_client()
    payload = client.list_messages(conversation_id)
    messages = payload.get("messages") or []
    st.session_state["messages"] = messages
    update_pending_from_messages(messages)
    # Prefetch images into session cache
    for message in messages:
        image_url = message.get("image_url")
        image_id = message.get("image_id")
        if image_url and image_id and image_id not in st.session_state.get("image_cache", {}):
            try:
                data = client.fetch_asset_bytes(image_url)
                st.session_state.setdefault("image_cache", {})[image_id] = data
            except ApiError:
                continue


def render_sidebar() -> None:
    user = st.session_state.get("current_user") or {}
    display = user.get("display_name") or user.get("username") or "User"

    with st.sidebar:
        st.markdown("### Atelier")
        st.caption(f"Signed in as **{display}**")
        st.markdown("---")

        if st.button("New Chat", use_container_width=True, type="primary"):
            try:
                client = get_client()
                created = client.create_conversation(title="New Chat")
                # Preserve previous conversations — refresh full list from API
                st.session_state["conversations"] = client.list_conversations()
                st.session_state["active_conversation_id"] = created["public_id"]
                st.session_state["messages"] = []
                st.session_state["pending_status"] = None
                st.session_state["ui_error"] = None
                st.rerun()
            except ApiError as exc:
                set_error(exc.message)
                st.rerun()

        st.markdown("#### Conversations")
        conversations = st.session_state.get("conversations") or []
        active_id = st.session_state.get("active_conversation_id")

        if not conversations:
            st.caption("No chats yet. Start a New Chat.")
        else:
            for conv in conversations:
                cid = conv["public_id"]
                title = conv.get("title") or "Untitled"
                is_active = cid == active_id
                label = f"{'● ' if is_active else ''}{title}"
                container = st.container()
                if is_active:
                    container.markdown('<div class="active-chat">', unsafe_allow_html=True)
                if container.button(label, key=f"sel_{cid}", use_container_width=True):
                    try:
                        st.session_state["active_conversation_id"] = cid
                        _load_messages(cid)
                        st.session_state["ui_error"] = None
                        st.rerun()
                    except ApiError as exc:
                        set_error(exc.message)
                        st.rerun()
                if is_active:
                    container.markdown("</div>", unsafe_allow_html=True)

        st.markdown("---")
        active_id = st.session_state.get("active_conversation_id")
        if active_id:
            with st.expander("Chat actions"):
                new_title = st.text_input(
                    "Rename",
                    value=next(
                        (
                            c["title"]
                            for c in conversations
                            if c["public_id"] == active_id
                        ),
                        "New Chat",
                    ),
                    key="rename_input",
                )
                if st.button("Save title", use_container_width=True):
                    try:
                        client = get_client()
                        client.rename_conversation(active_id, new_title.strip() or "New Chat")
                        st.session_state["conversations"] = client.list_conversations()
                        st.rerun()
                    except ApiError as exc:
                        set_error(exc.message)
                        st.rerun()

                st.markdown("Delete this conversation?")
                confirm = st.checkbox("I understand this cannot be undone", key="del_confirm")
                if st.button("Delete chat", use_container_width=True, disabled=not confirm):
                    try:
                        client = get_client()
                        client.delete_conversation(active_id)
                        st.session_state["conversations"] = client.list_conversations()
                        remaining = st.session_state["conversations"]
                        if remaining:
                            st.session_state["active_conversation_id"] = remaining[0][
                                "public_id"
                            ]
                            _load_messages(remaining[0]["public_id"])
                        else:
                            st.session_state["active_conversation_id"] = None
                            st.session_state["messages"] = []
                            st.session_state["pending_status"] = None
                        st.rerun()
                    except ApiError as exc:
                        set_error(exc.message)
                        st.rerun()

        st.markdown("---")
        if st.button("Log out", use_container_width=True):
            clear_auth_state(session_expired=False)
            st.rerun()
