# Phase 5 — Security Review Report

**Date:** 2026-08-05  
**Scope:** `backend/` + `frontend/` (AI services, FastAPI, Streamlit)  
**Deployment:** Not in scope (no AWS)

## Summary

Object-level authorization for conversations, messages, generation, follow-ups, and assets was already strong (JWT-derived user + ownership filters + 404 on cross-user access). Phase 5 fixed remaining gaps around secrets, rate limiting, disk cleanup, information disclosure, forged message roles, MIME spoofing, CORS defaults, and frontend title XSS.

## Issues found and fixes applied

| Issue | Severity | Files | Fix applied |
|-------|----------|-------|-------------|
| Placeholder JWT secret accepted | Critical | `app/core/config.py` | Reject secrets containing placeholder markers unless `ALLOW_INSECURE_JWT_DEFAULT=true`; require ≥32 chars |
| Missing `security.py` source | High | `app/core/security.py` | Restored Argon2 + JWT helpers with `exp`/`sub` required |
| No auth/AI rate limiting | High | `app/core/rate_limit.py`, `api/auth.py`, `api/generation.py` | Per-IP login/signup and per-user generate limits |
| Conversation delete left files on disk | Medium | `conversation_service.py`, `api/conversations.py` | Collect paths then `storage.delete_if_exists` after DB commit |
| Workflow `error=str(exc)` leaked internals | Medium | `furniture_workflow.py`, `generation_service.py` | Client receives `internal_error` / generic assistant text only |
| Clients could set message `role=assistant` | Medium | `schemas/generation.py`, `generation_service.py`, `api/generation.py` | Force `role=user`; drop public role field |
| Chat title XSS via `unsafe_allow_html` | Medium | `frontend/components/chat.py` | HTML-escape titles before render |
| Storage paths in API (`image_path`) | Low | `api/conversations.py`, `api/generation.py` | Omit `image_path` from public responses; use `image_id`/`image_url` |
| MIME spoofing (header vs content) | Low | `storage_service.py` | Reject when declared MIME ≠ Pillow-detected format |
| No CORS policy | Low | `main.py`, config | Optional restricted `CORS_ORIGINS` (empty = no CORS middleware; Streamlit is server-side) |
| Unhandled exceptions | Low | `main.py` | Central handlers; no stack traces unless `debug=true` |

## Already solid (verified, not newly broken)

- Ownership checks on conversations / messages / pending / assets / generate / follow-up
- Identity only from JWT `sub` (never trust client `user_id`)
- Inactive users rejected at login and on authenticated routes
- Argon2 password hashes; hashes never returned in `UserPublic`
- Generic invalid-login message (no username enumeration)
- Upload: UUID filenames, size limit, Pillow validate+re-encode, path confinement
- No global `last_generated_image`; images scoped by `(user_id, conversation_id)`
- GPU inference via `asyncio.Semaphore` + `asyncio.to_thread`
- Streamlit: Bearer header, logout/401 clear session, assets fetched with auth

## Remaining limitations / production recommendations

1. **In-process rate limiter** is per-worker only — use Redis/API gateway limits in multi-worker production.
2. **Single Uvicorn worker** recommended on GPU hosts to avoid duplicated VRAM.
3. **Set a strong `JWT_SECRET_KEY`** via secrets manager; never enable `ALLOW_INSECURE_JWT_DEFAULT` in production.
4. **TLS termination** and reverse-proxy request size limits at the edge.
5. **Disk cleanup** is best-effort after DB commit — orphaned files possible if process crashes mid-delete; periodic GC job recommended.
6. **Password policy** is length-only — consider complexity / breach list checks.
7. **Audit logging** of auth failures and asset access for SOC/monitoring.
8. **Dependency scanning** (pip-audit / Snyk) and container hardening when deployment begins (Phase 6+).

## Test results (Phase 5)

- Backend: **72 passed** (`tests/test_auth.py`, `test_conversations.py`, `test_generation.py`, `test_security.py`, `test_workflow.py`)
- Frontend: **9 passed** (`tests/test_api_client.py`, `test_session_manager.py`)
- Required cases 1–45 are covered across these suites (mocked AI; no real model loads).

## Test / coverage commands

```powershell
cd backend
$env:LOAD_AI_MODELS="false"
$env:JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256"
py -3.10 -m pytest tests/ -v
py -3.10 -m pip install pytest-cov
py -3.10 -m pytest tests/ --cov=app --cov-report=term-missing

cd ../frontend
py -3.10 -m pytest tests/ -v
```
