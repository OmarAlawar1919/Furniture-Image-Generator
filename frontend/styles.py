"""Premium furniture-atelier visual theme for Streamlit.

Design reference:
https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/Design-Premium-AI-Furniture-UI
(If Figma is unavailable, this CSS approximates a modern premium AI chat UI.)
"""

from __future__ import annotations

import streamlit as st

CUSTOM_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@500;600;700&family=Outfit:wght@300;400;500;600&display=swap');

:root {
  --ink: #1c1917;
  --ink-soft: #44403c;
  --paper: #f7f3ee;
  --paper-2: #efe8df;
  --panel: rgba(255, 252, 248, 0.88);
  --line: #ddd4c8;
  --accent: #2f5d50;
  --accent-hover: #244a40;
  --accent-soft: #dce8e3;
  --warn: #9a3412;
  --shadow: 0 18px 50px rgba(28, 25, 23, 0.08);
  --radius: 18px;
  --font-display: 'Cormorant Garamond', Georgia, serif;
  --font-body: 'Outfit', 'Segoe UI', sans-serif;
}

html, body, [class*="css"] {
  font-family: var(--font-body);
  color: var(--ink);
}

.stApp {
  background:
    radial-gradient(1200px 600px at 10% -10%, #e8dfd2 0%, transparent 55%),
    radial-gradient(900px 500px at 100% 0%, #d7e3dd 0%, transparent 50%),
    linear-gradient(165deg, #fbf8f4 0%, #f3ebe3 48%, #ebe3d8 100%);
}

/* Hide default Streamlit chrome noise */
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
header { visibility: hidden; }

.block-container {
  padding-top: 1.2rem;
  padding-bottom: 2rem;
  max-width: 1200px;
}

h1, h2, h3, .brand-title {
  font-family: var(--font-display) !important;
  letter-spacing: 0.01em;
  color: var(--ink) !important;
}

.brand-mark {
  font-family: var(--font-display);
  font-size: 2.6rem;
  font-weight: 700;
  line-height: 1.05;
  margin: 0;
  color: var(--ink);
}

.brand-sub {
  margin-top: 0.35rem;
  color: var(--ink-soft);
  font-weight: 300;
  font-size: 1.02rem;
}

.auth-shell {
  max-width: 440px;
  margin: 4vh auto 0 auto;
  padding: 2rem 1.75rem 1.5rem;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 24px;
  box-shadow: var(--shadow);
  backdrop-filter: blur(10px);
}

.auth-shell .subtle {
  color: var(--ink-soft);
  font-size: 0.92rem;
  margin-bottom: 1.25rem;
}

.chat-hero {
  padding: 0.25rem 0 0.75rem 0;
}

.chat-hero h1 {
  font-size: 2rem !important;
  margin-bottom: 0.15rem !important;
}

.msg-row {
  display: flex;
  margin: 0.65rem 0;
}

.msg-row.user { justify-content: flex-end; }
.msg-row.assistant { justify-content: flex-start; }

.bubble {
  max-width: min(720px, 92%);
  padding: 0.85rem 1.05rem;
  border-radius: 16px;
  border: 1px solid var(--line);
  line-height: 1.45;
  font-size: 0.98rem;
}

.bubble.user {
  background: var(--accent);
  color: #f8faf9;
  border-color: transparent;
  border-bottom-right-radius: 6px;
}

.bubble.assistant {
  background: #fffdfb;
  color: var(--ink);
  border-bottom-left-radius: 6px;
}

.bubble .meta {
  font-size: 0.75rem;
  opacity: 0.7;
  margin-bottom: 0.35rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}

.pending-banner {
  margin: 0.75rem 0 1rem;
  padding: 0.85rem 1rem;
  border-radius: 14px;
  background: var(--accent-soft);
  border: 1px solid #c5d7cf;
  color: var(--accent-hover);
  font-size: 0.92rem;
}

.empty-state {
  text-align: center;
  padding: 3.5rem 1.5rem;
  border: 1px dashed var(--line);
  border-radius: var(--radius);
  background: rgba(255,255,255,0.45);
  color: var(--ink-soft);
}

.empty-state strong {
  display: block;
  font-family: var(--font-display);
  font-size: 1.6rem;
  color: var(--ink);
  margin-bottom: 0.35rem;
}

div[data-testid="stSidebar"] {
  background: linear-gradient(180deg, #1f2926 0%, #18201e 100%);
  border-right: 1px solid #101614;
}

div[data-testid="stSidebar"] * {
  color: #e8efeC !important;
}

div[data-testid="stSidebar"] .stButton > button {
  background: transparent;
  border: 1px solid rgba(232, 239, 236, 0.18);
  color: #e8efeC !important;
  border-radius: 12px;
  transition: background 160ms ease, border-color 160ms ease;
}

div[data-testid="stSidebar"] .stButton > button:hover {
  background: rgba(232, 239, 236, 0.08);
  border-color: rgba(232, 239, 236, 0.35);
}

div[data-testid="stSidebar"] .active-chat > button {
  background: rgba(47, 93, 80, 0.55) !important;
  border-color: rgba(220, 232, 227, 0.45) !important;
}

.stButton > button[kind="primary"],
.stButton > button[data-testid="baseButton-primary"] {
  background: var(--accent);
  border: none;
  color: white;
  border-radius: 12px;
  font-weight: 500;
  transition: background 160ms ease, transform 160ms ease;
}

.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="baseButton-primary"]:hover {
  background: var(--accent-hover);
  transform: translateY(-1px);
}

.stTextInput input, .stTextArea textarea {
  border-radius: 12px !important;
  border-color: var(--line) !important;
  background: #fffdfb !important;
}

[data-testid="stFileUploader"] {
  border: 1px dashed var(--line);
  border-radius: 14px;
  padding: 0.35rem;
  background: rgba(255,253,251,0.7);
}

.img-card {
  margin-top: 0.65rem;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid var(--line);
  background: #fff;
}
"""


def apply_theme() -> None:
    st.markdown(f"<style>{CUSTOM_CSS}</style>", unsafe_allow_html=True)
