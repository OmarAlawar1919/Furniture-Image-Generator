"""Message list rendering with authenticated image display."""

from __future__ import annotations

from typing import Any, Optional

import streamlit as st

from api_client import ApiError, PENDING_STATUSES
from session_manager import get_cached_image, get_client, cache_image


def _ensure_image_bytes(message: dict[str, Any]) -> Optional[bytes]:
    image_id = message.get("image_id")
    image_url = message.get("image_url")
    if not image_id or not image_url:
        return None
    cached = get_cached_image(str(image_id))
    if cached is not None:
        return cached
    try:
        data = get_client().fetch_asset_bytes(image_url)
        cache_image(str(image_id), data)
        return data
    except ApiError:
        return None


def render_messages(messages: list[dict[str, Any]]) -> None:
    if not messages:
        st.markdown(
            """
            <div class="empty-state">
              <strong>Start designing</strong>
              Describe a piece of furniture, or upload a room photo to edit or rearrange.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for message in messages:
        role = message.get("role", "assistant")
        if role == "system":
            continue
        css_role = "user" if role == "user" else "assistant"
        label = "You" if role == "user" else "Atelier"
        content = message.get("content") or ""
        # Escape minimal HTML
        safe = (
            content.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br>")
        )
        st.markdown(
            f"""
            <div class="msg-row {css_role}">
              <div class="bubble {css_role}">
                <div class="meta">{label}</div>
                <div>{safe}</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        image_bytes = _ensure_image_bytes(message)
        if image_bytes:
            st.image(image_bytes, use_container_width=True)
            image_id = str(message.get("image_id"))
            st.download_button(
                label="Download image",
                data=image_bytes,
                file_name=f"atelier-{image_id[:8]}.png",
                mime="image/png",
                key=f"dl_{message.get('public_id')}",
            )

    # Pending banner from last assistant status
    pending = st.session_state.get("pending_status")
    if pending in PENDING_STATUSES:
        hints = {
            "awaiting_user_decision": "Waiting for optional furniture details (or reply “no” to continue).",
            "awaiting_rearrangement": "Describe the specific rearrangement you want.",
            "awaiting_edit": "Describe the exact edit you want on the furniture image.",
            "need_image": "Upload an image or generate furniture first, then continue.",
        }
        st.markdown(
            f'<div class="pending-banner">{hints.get(pending, "Waiting for your reply…")}</div>',
            unsafe_allow_html=True,
        )
