"""Main chat composer: prompt, upload, send, loading, generation."""

from __future__ import annotations

import streamlit as st

from api_client import ApiError
from components.messages import render_messages
from session_manager import (
    cache_image,
    get_client,
    set_error,
    should_use_follow_up,
    update_pending_from_messages,
)

ALLOWED_TYPES = ["png", "jpg", "jpeg", "webp"]


def _refresh_conversations() -> None:
    client = get_client()
    st.session_state["conversations"] = client.list_conversations()


def _reload_active_messages() -> None:
    cid = st.session_state.get("active_conversation_id")
    if not cid:
        st.session_state["messages"] = []
        return
    payload = get_client().list_messages(cid)
    messages = payload.get("messages") or []
    st.session_state["messages"] = messages
    update_pending_from_messages(messages)
    for message in messages:
        image_url = message.get("image_url")
        image_id = message.get("image_id")
        if image_url and image_id and image_id not in st.session_state.get("image_cache", {}):
            try:
                data = get_client().fetch_asset_bytes(image_url)
                cache_image(str(image_id), data)
            except ApiError:
                continue


def render_chat() -> None:
    active_id = st.session_state.get("active_conversation_id")
    conversations = st.session_state.get("conversations") or []
    title = next(
        (c.get("title") for c in conversations if c.get("public_id") == active_id),
        "Atelier",
    )

    st.markdown('<div class="chat-hero">', unsafe_allow_html=True)
    # Escape user-controlled titles (XSS hardening)
    safe_title = (
        str(title)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    st.markdown(f"<h1>{safe_title}</h1>", unsafe_allow_html=True)
    st.caption("Generate · Edit · Rearrange — powered by your FastAPI studio")
    st.markdown("</div>", unsafe_allow_html=True)

    if not active_id:
        st.markdown(
            """
            <div class="empty-state">
              <strong>No chat selected</strong>
              Click <em>New Chat</em> in the sidebar to begin.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    # Ensure messages loaded
    if not st.session_state.get("messages") and active_id:
        try:
            _reload_active_messages()
        except ApiError as exc:
            set_error(exc.message)

    render_messages(st.session_state.get("messages") or [])

    st.markdown("---")
    prompt = st.text_area(
        "Describe furniture, an edit, or a rearrangement",
        height=100,
        placeholder="e.g. A modern oak lounge chair with linen upholstery…",
        key="composer_prompt",
        label_visibility="collapsed",
    )
    uploaded = st.file_uploader(
        "Optional image (PNG, JPG, WEBP)",
        type=ALLOWED_TYPES,
        key="composer_upload",
    )

    col_send, col_hint = st.columns([1, 3])
    with col_send:
        send = st.button("Send", type="primary", use_container_width=True)
    with col_hint:
        if should_use_follow_up():
            st.caption("Continuing a pending follow-up for this conversation.")
        else:
            st.caption("Text only, or text + image.")

    if send:
        text = (prompt or "").strip()
        if not text:
            set_error("Please enter a prompt.")
            st.rerun()
        if not active_id:
            set_error("Select or create a conversation first.")
            st.rerun()

        image_bytes = None
        image_filename = None
        image_mime = None
        if uploaded is not None:
            image_bytes = uploaded.getvalue()
            image_filename = uploaded.name
            image_mime = uploaded.type or "application/octet-stream"

        client = get_client()
        with st.spinner("Working with the studio models…"):
            try:
                if should_use_follow_up():
                    result = client.follow_up(
                        active_id,
                        prompt=text,
                        image_bytes=image_bytes,
                        image_filename=image_filename,
                        image_mime=image_mime,
                    )
                else:
                    result = client.generate(
                        active_id,
                        prompt=text,
                        image_bytes=image_bytes,
                        image_filename=image_filename,
                        image_mime=image_mime,
                    )

                # Cache newly returned image
                image_url = result.get("image_url")
                image_id = result.get("image_id")
                if image_url and image_id:
                    try:
                        data = client.fetch_asset_bytes(image_url)
                        cache_image(str(image_id), data)
                    except ApiError:
                        pass

                _refresh_conversations()
                _reload_active_messages()
                st.session_state["composer_prompt"] = ""
                st.rerun()
            except ApiError as exc:
                set_error(exc.message)
                st.rerun()
