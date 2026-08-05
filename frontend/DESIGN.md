# Design reference for Phase 4 Streamlit UI
#
# Primary Figma Make file:
# https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/Design-Premium-AI-Furniture-UI?fullscreen=1&t=0geU9tEnH2phRuhn-1
#
# Also referenced in:
# - frontend/config.py  -> FrontendSettings.design_url
# - frontend/styles.py  -> header comment
# - frontend/app.py     -> module docstring + Connection expander
#
# Sign-up behavior: after successful registration the UI automatically logs in
# via POST /api/auth/login and stores only the JWT in session state (never the password).
