"""Login and sign-up forms.

Sign-up behavior: after successful registration the client automatically logs in
via POST /api/auth/login (no password is stored; only the JWT is kept in session).
"""

from __future__ import annotations

import streamlit as st

from api_client import ApiError
from session_manager import (
    get_client,
    set_authenticated,
    set_error,
    set_info,
)


def render_login() -> None:
    st.markdown('<div class="auth-shell">', unsafe_allow_html=True)
    st.markdown('<p class="brand-mark">Atelier</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="brand-sub">Premium AI furniture studio</p>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<p class="subtle">Sign in to continue designing, editing, and rearranging furniture.</p>',
        unsafe_allow_html=True,
    )

    if st.session_state.get("session_expired_notice"):
        st.warning("Your session expired. Please sign in again.")
        st.session_state["session_expired_notice"] = False

    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Username", autocomplete="username")
        password = st.text_input(
            "Password", type="password", autocomplete="current-password"
        )
        submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)

    if submitted:
        if not username.strip() or not password:
            set_error("Enter both username and password.")
            st.rerun()
        try:
            client = get_client()
            token = client.login(username=username.strip(), password=password)
            user = client.me()
            set_authenticated(token, user)
            set_info(None)
            # Load conversations on entry
            st.session_state["conversations"] = client.list_conversations()
            if st.session_state["conversations"]:
                st.session_state["active_conversation_id"] = st.session_state[
                    "conversations"
                ][0]["public_id"]
            st.rerun()
        except ApiError as exc:
            set_error(exc.message)
            st.rerun()

    st.markdown("---")
    if st.button("Create an account", use_container_width=True):
        st.session_state["page"] = "signup"
        st.session_state["ui_error"] = None
        st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def render_signup() -> None:
    st.markdown('<div class="auth-shell">', unsafe_allow_html=True)
    st.markdown('<p class="brand-mark">Join Atelier</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="subtle">Create an account. After sign-up you are signed in automatically.</p>',
        unsafe_allow_html=True,
    )

    with st.form("signup_form", clear_on_submit=False):
        username = st.text_input("Username", help="Letters, numbers, _ and - (min 3)")
        display_name = st.text_input("Display name (optional)")
        password = st.text_input("Password", type="password", help="At least 8 characters")
        password2 = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button(
            "Create account", type="primary", use_container_width=True
        )

    if submitted:
        if password != password2:
            set_error("Passwords do not match.")
            st.rerun()
        try:
            client = get_client()
            client.signup(
                username=username.strip(),
                password=password,
                display_name=display_name.strip() or None,
            )
            # Auto-login after successful registration
            token = client.login(username=username.strip(), password=password)
            user = client.me()
            set_authenticated(token, user)
            st.session_state["conversations"] = client.list_conversations()
            st.session_state["active_conversation_id"] = None
            st.session_state["messages"] = []
            set_info("Welcome — your account is ready.")
            st.rerun()
        except ApiError as exc:
            set_error(exc.message)
            st.rerun()

    st.markdown("---")
    if st.button("Back to sign in", use_container_width=True):
        st.session_state["page"] = "login"
        st.session_state["ui_error"] = None
        st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)
