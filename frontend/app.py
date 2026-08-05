"""Atelier — Streamlit frontend for the Furniture AI FastAPI backend.

Design reference (open while refining visuals):
https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/Design-Premium-AI-Furniture-UI?fullscreen=1&t=0geU9tEnH2phRuhn-1

This app never loads AI models — all inference goes through FastAPI over HTTP.
"""

from __future__ import annotations

from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

import streamlit as st

from components.auth_forms import render_login, render_signup
from components.chat import render_chat
from components.sidebar import render_sidebar
from config import get_settings
from session_manager import (
    consume_flash,
    init_session_state,
    is_authenticated,
)
from styles import apply_theme

st.set_page_config(
    page_title="Atelier · AI Furniture",
    page_icon="A",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_session_state()
apply_theme()

settings = get_settings()

# Flash messages
err, info = consume_flash()
if err:
    st.error(err)
if info:
    st.info(info)

if not is_authenticated():
    page = st.session_state.get("page", "login")
    if page == "signup":
        render_signup()
    else:
        render_login()
    with st.expander("Connection"):
        st.caption(f"Backend: `{settings.backend_url}`")
        st.caption(f"Design reference: {settings.design_url}")
else:
    render_sidebar()
    render_chat()
