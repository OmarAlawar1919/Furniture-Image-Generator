# Furniture AI (Atelier)

End-to-end multi-user AI furniture design assistant: **FastAPI** backend, **Streamlit** frontend (“Atelier”), **PostgreSQL**, JWT auth, persistent chat history, protected image storage, and optional **NVIDIA GPU** inference — packaged for local Docker Compose and AWS EC2 GPU deployment.

---

## Table of contents

1. [What this project does](#1-what-this-project-does)
2. [High-level architecture](#2-high-level-architecture)
3. [Repository layout](#3-repository-layout)
4. [How the pieces fit together](#4-how-the-pieces-fit-together)
5. [Security model (important)](#5-security-model-important)
6. [Prerequisites](#6-prerequisites)
7. [Quick start — Docker (recommended)](#7-quick-start--docker-recommended)
8. [Quick start — local Python (dev / tests)](#8-quick-start--local-python-dev--tests)
9. [Environment variables](#9-environment-variables)
10. [API overview](#10-api-overview)
11. [AI models and storage](#11-ai-models-and-storage)
12. [Database and migrations](#12-database-and-migrations)
13. [GPU / CPU](#13-gpu--cpu)
14. [Reverse proxy](#14-reverse-proxy)
15. [AWS deployment](#15-aws-deployment)
16. [Operations (logs, backup, update)](#16-operations-logs-backup-update)
17. [Automated tests](#17-automated-tests)
18. [Troubleshooting](#18-troubleshooting)
19. [Documentation index](#19-documentation-index)
20. [Production checklist (summary)](#20-production-checklist-summary)

---

## 1. What this project does

Users sign up, log in, and chat with an AI workflow that can:

- **Classify** furniture-related prompts
- **Generate** furniture images (Stable Diffusion)
- **Edit / rearrange** images (Qwen Image Edit) using an upload or the latest image in that conversation
- Ask **follow-up** questions when specs are missing (pending workflow state per conversation)

Everything is **scoped to the logged-in user**: conversations, messages, pending state, uploads, and generated assets cannot be accessed by another user.

The Streamlit UI never loads models. It talks to FastAPI over HTTP with a Bearer JWT.

---

## 2. High-level architecture

```text
                    Internet / browser
                            |
              ┌─────────────┴─────────────┐
              │  Optional reverse proxy   │
              │  Nginx or Caddy (:80/443) │
              └─────────────┬─────────────┘
                            |
         ┌──────────────────┼──────────────────┐
         │                  │                  │
         ▼                  ▼                  │
  Streamlit :8501     FastAPI :8000            │
  (Atelier UI)        (auth, chat, AI, assets) │
         │                  │                  │
         │  BACKEND_URL     │                  │
         │  http://backend:8000                │
         │                  │                  │
         │         ┌────────┴────────┐         │
         │         │                 │         │
         │         ▼                 ▼         │
         │   PostgreSQL         Volumes        │
         │   (private)      user_storage       │
         │                  hf_cache (models)  │
         │                  postgres_data      │
         └─────────────────────────────────────┘
```

| Layer | Role |
|-------|------|
| **Frontend** | Login/signup, sidebar chats, messaging, uploads; session + JWT only |
| **Backend** | Auth, ownership checks, DB, file storage, AI workflow, inference semaphore |
| **PostgreSQL** | Users, conversations, messages, pending state, asset metadata |
| **Volumes** | Uploaded/generated images + Hugging Face model cache |

---

## 3. Repository layout

```text
hhhhh/
├── README.md                      ← this file
├── .env.example                   ← Compose / production env template
├── docker-compose.yml             ← db, migrate, backend, frontend, optional proxy
├── docker-compose.gpu.yml         ← NVIDIA GPU + CUDA PyTorch wheels
├── backend/
│   ├── Dockerfile
│   ├── docker-entrypoint.sh       ← serve | migrate | alembic
│   ├── alembic/ + alembic.ini
│   ├── app/
│   │   ├── main.py                ← FastAPI app, /health, /ready
│   │   ├── api/                   ← auth, conversations, generation, assets
│   │   ├── core/                  ← config, JWT/Argon2, rate limits, logging
│   │   ├── db/                    ← SQLAlchemy models + session
│   │   ├── services/              ← auth, conversations, storage, AI workflow
│   │   ├── repositories/
│   │   └── schemas/
│   ├── tests/                     ← Pytest (mocked AI)
│   ├── requirements.txt
│   └── SECURITY_REPORT.md
├── frontend/
│   ├── Dockerfile
│   ├── app.py                     ← Streamlit entry (“Atelier”)
│   ├── api_client.py              ← HTTP client + Bearer auth
│   ├── session_manager.py
│   ├── components/                ← auth, sidebar, chat, messages
│   ├── tests/
│   └── requirements.txt
├── deploy/
│   ├── nginx/                     ← reverse proxy (WebSocket + large uploads)
│   ├── caddy/
│   └── scripts/backup.sh, restore.sh
└── docs/
    ├── DEPLOYMENT.md
    ├── AWS_GPU_DEPLOYMENT.md
    ├── OPERATIONS.md
    └── PRODUCTION_CHECKLIST.md
```

---

## 4. How the pieces fit together

### Request flow (chat + generate)

1. User logs in via Streamlit → FastAPI `/api/auth/login` → JWT stored in Streamlit session.
2. Streamlit calls protected APIs with `Authorization: Bearer <token>`.
3. Backend validates JWT (`sub` = user public id), loads the user, rejects inactive users.
4. Conversation / message / generate / asset routes always filter by **`current_user.id`** from the token — never trust a client-supplied `user_id`.
5. Generation runs through `InferenceGateway` (`asyncio.Semaphore` + `asyncio.to_thread`) so GPU work does not block the event loop unboundedly and does not share per-user image state globally.
6. Images are stored under `STORAGE_ROOT/users/<user_uuid>/...` with UUID filenames; downloads go through `/api/assets/{id}` with ownership checks.

### Identity rules

- JWT subject = user `public_id` (UUID).
- Cross-user access returns **404** (not 403), to avoid leaking existence of other users’ resources.
- Message create always forces `role=user` (clients cannot forge assistant/system messages).

### No shared AI user state

- Models may be loaded once per process (`ModelManager`).
- There is **no** global `last_generated_image`.
- Latest image for edit/rearrange is resolved per **(user, conversation)**.

---

## 5. Security model (important)

| Area | Behavior |
|------|----------|
| Passwords | Argon2 hashes; never returned in API responses |
| JWT | Signed + expiry checked; secret from env (≥32 chars; placeholders rejected) |
| Login errors | Generic “Invalid username or password” (no username enumeration) |
| Files | UUID names, size limit, Pillow validate + re-encode, path confinement, ownership on download |
| Rate limits | Login / signup / generate (in-process; use Redis/gateway in multi-worker prod) |
| CORS | Optional restricted origins (`CORS_ORIGINS`) |
| Errors | No stack traces unless debug |

Full review: [backend/SECURITY_REPORT.md](backend/SECURITY_REPORT.md).

---

## 6. Prerequisites

### Docker path (recommended)

- Docker Engine + Docker Compose v2
- For GPU: NVIDIA driver + [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- Disk: plan **50–100+ GB** if you warm-load SD + GGUF edit models
- Free ports: `8000`, `8501` (and `80` if using the proxy profile)

### Local Python path (dev / CI tests)

- Python 3.10+
- Optional: CUDA-capable PyTorch if you run real inference outside Docker

---

## 7. Quick start — Docker (recommended)

### 7.1 Create `.env`

```bash
cp .env.example .env
```

Edit `.env` and set at least:

```bash
# Generate a strong secret (placeholder values are REJECTED by the app)
openssl rand -hex 32
```

```env
JWT_SECRET_KEY=<paste-openssl-output-here>
POSTGRES_PASSWORD=<strong-password>
DATABASE_URL=postgresql+psycopg://app_user:<strong-password>@db:5432/app_db
BACKEND_URL=http://backend:8000
```

> Inside Docker, the frontend **must** use `http://backend:8000` (Compose DNS).  
> `http://localhost:8000` inside the frontend container points at the frontend itself and will fail.

### 7.2 Start (CPU)

```bash
docker compose up -d --build
```

CPU inference is slow. For CPU-only hosts set `FORCE_CPU=true` in `.env` and expect long generation times.

### 7.3 Start (GPU)

```bash
# Host checks
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi

docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Keep **`UVICORN_WORKERS=1`**. Extra workers can each load another full model copy into VRAM. Concurrency is controlled by `INFERENCE_CONCURRENCY` (semaphore).

### 7.4 Verify

```bash
curl http://localhost:8000/health    # liveness
curl http://localhost:8000/ready     # models ready (may 503 until first download finishes)
curl http://localhost:8501/_stcore/health
```

Open the UI: **http://localhost:8501**

### 7.5 Optional reverse proxy

```bash
docker compose --profile proxy up -d
# http://localhost  → Streamlit; /api → FastAPI
```

### 7.6 Stop

```bash
docker compose down          # keep volumes (DB, images, model cache)
docker compose down -v       # DESTROYS all named volumes — irreversible
```

---

## 8. Quick start — local Python (dev / tests)

Use this for development and **mocked** tests without Docker. Real model inference still needs GPU/CPU deps from `backend/requirements.txt`.

### Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set JWT_SECRET_KEY=... (openssl rand -hex 32)

# API without loading huge models (good for UI wiring / auth tests)
set LOAD_AI_MODELS=false          # Windows PowerShell: $env:LOAD_AI_MODELS="false"
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

### Frontend (another terminal)

```bash
cd frontend
python -m venv .venv
pip install -r requirements.txt
cp .env.example .env
# BACKEND_URL=http://localhost:8000
streamlit run app.py
```

### Migrations (local Postgres or SQLite)

```bash
cd backend
alembic upgrade head
alembic current
```

---

## 9. Environment variables

Root template: [`.env.example`](.env.example).

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | SQLAlchemy URL (`postgresql+psycopg://...` in Compose) |
| `JWT_SECRET_KEY` | HS256 secret (≥32 chars; no placeholder phrases) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT lifetime (default 60) |
| `STORAGE_ROOT` | Image root (`/app/storage` in containers) |
| `BACKEND_URL` | Streamlit → FastAPI base URL |
| `CORS_ORIGINS` | Comma-separated browser origins (optional) |
| `LOAD_AI_MODELS` / `WARM_LOAD_MODELS` | Load / eagerly warm models at startup |
| `INFERENCE_CONCURRENCY` | GPU/CPU inference semaphore size (default 1) |
| `UVICORN_WORKERS` | **Keep 1** on GPU hosts |
| `FORCE_CPU` | Force CPU device |
| `HF_HOME` | Hugging Face cache (`/models/huggingface`) |
| `HUGGINGFACE_TOKEN` | Optional token for gated models (never commit) |
| `MAX_UPLOAD_BYTES` | Upload size limit |
| Rate limit vars | Login / signup / generate per minute |

---

## 10. API overview

Base URL: `http://localhost:8000` (or via proxy `/api/...`).

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/auth/signup` | No | Create user |
| POST | `/api/auth/login` | No | Get access token |
| GET | `/api/auth/me` | Yes | Current user |
| GET/POST | `/api/conversations` | Yes | List / create chats |
| GET/PATCH/DELETE | `/api/conversations/{id}` | Yes | Get / rename / delete (owner only) |
| GET/POST | `/api/conversations/{id}/messages` | Yes | History / save user message |
| POST | `/api/conversations/{id}/generate` | Yes | Run AI generation (optional image upload) |
| POST | `/api/conversations/{id}/follow-up` | Yes | Continue pending workflow |
| GET | `/api/assets/{id}` | Yes | Download owned image |
| GET | `/health` | No | Liveness |
| GET | `/ready` | No | Readiness (models loaded) |

Interactive docs (dev): `http://localhost:8000/docs`

---

## 11. AI models and storage

### Models (defaults)

| Component | Default ID / file |
|-----------|-------------------|
| Image generation | `runwayml/stable-diffusion-v1-5` |
| Zero-shot classifier | `MoritzLaurer/ModernBERT-base-zeroshot-v2.0` |
| Text (GGUF) | `Qwen/Qwen2.5-3B-Instruct-GGUF` → `qwen2.5-3b-instruct-q4_k_m.gguf` |
| Image edit (GGUF) | `QuantStack/Qwen-Image-Edit-2509-GGUF` + base pipeline |

### Caching behavior

- **Docker build does not download weights.**
- On first start with `WARM_LOAD_MODELS=true`, the backend downloads into the **`furniture_ai_hf_cache`** volume (`HF_HOME=/models/huggingface`).
- Restarts reuse the cache (no full re-download if intact).
- User uploads/generated images live in **`furniture_ai_user_storage`** → `/app/storage`.

### Permissions

Containers run as UID **10001**. If you bind-mount host directories, `chown -R 10001:10001` those paths.

---

## 12. Database and migrations

Compose starts PostgreSQL, then a **one-shot `migrate` service** (`alembic upgrade head`), then the backend. That avoids concurrent migration races.

```bash
# Status
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic history

# Apply manually
docker compose run --rm migrate migrate

# Downgrade one revision (only when intentional)
docker compose run --rm migrate alembic downgrade -1
```

For stronger production reliability, move Postgres to **Amazon RDS** and point `DATABASE_URL` at it (see AWS guide). Do **not** expose port `5432` publicly.

---

## 13. GPU / CPU

| Mode | How |
|------|-----|
| GPU | `docker-compose.yml` + `docker-compose.gpu.yml` (PyTorch `cu121` wheels + NVIDIA device) |
| CPU | Default Compose; set `FORCE_CPU=true`; expect slow diffusion |

Verify CUDA inside the backend container:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec backend \
  python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu')"
```

---

## 14. Reverse proxy

- **Nginx:** `deploy/nginx/` — Streamlit WebSockets, `/api` → FastAPI, `client_max_body_size 25m`, forwarding headers, HTTPS-ready template.
- **Caddy:** `deploy/caddy/Caddyfile` — automatic HTTPS when `PUBLIC_HOST` is set.

PostgreSQL is never proxied.

```bash
docker compose --profile proxy up -d
```

---

## 15. AWS deployment

Full step-by-step (EC2 GPU, AMI, storage, security group, Docker, NVIDIA toolkit, `.env`, Compose, migrations, health, reboot, updates):

→ **[docs/AWS_GPU_DEPLOYMENT.md](docs/AWS_GPU_DEPLOYMENT.md)**

Suggested first layout:

```text
Internet → SG (22 from your IP, 80/443) → Nginx/Caddy → Streamlit + FastAPI → Postgres (Compose or RDS) → persistent volumes
```

Security group guidance: open **SSH (trusted IP)**, **HTTP**, **HTTPS** only. Keep **5432** (and preferably **8000/8501**) private behind the proxy.

---

## 16. Operations (logs, backup, update)

### Logs

```bash
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f db
```

### Restart

```bash
docker compose restart backend
docker compose down && docker compose up -d
```

### Backup / restore

```bash
chmod +x deploy/scripts/*.sh
./deploy/scripts/backup.sh                 # postgres.dump + user_storage.tar.gz
./deploy/scripts/restore.sh backups/<ts>   # overwrites live DB + image volume
```

Do **not** put real `.env` secrets into public backups. Details: [docs/OPERATIONS.md](docs/OPERATIONS.md).

### Safe update

```bash
./deploy/scripts/backup.sh
git pull
docker compose build backend frontend
docker compose up -d
docker compose run --rm migrate alembic current
curl http://localhost:8000/health
```

---

## 17. Automated tests

Standard tests **mock AI** — they do not download large models. Suitable for CI.

### Backend

```bash
cd backend
# PowerShell
$env:LOAD_AI_MODELS="false"
$env:JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256"
py -3.10 -m pytest tests/ -v

# Coverage
py -3.10 -m pip install pytest-cov
py -3.10 -m pytest tests/ --cov=app --cov-report=term-missing
```

Coverage includes: signup/login/JWT, conversation isolation, generation/asset IDOR checks, upload validation, pending-state isolation, rate limits, no global image state.

### Frontend

```bash
cd frontend
py -3.10 -m pytest tests/ -v
```

Coverage includes: Authorization header, logout / 401 clearing session, authenticated asset fetch, New Chat preserving prior chats.

---

## 18. Troubleshooting

| Symptom | What to check |
|---------|----------------|
| Backend won’t start / JWT error | Replace placeholder `JWT_SECRET_KEY` with `openssl rand -hex 32` |
| Frontend can’t reach API | `BACKEND_URL=http://backend:8000` inside Compose (not localhost) |
| `/ready` is 503 | Models still downloading or OOM; `docker compose logs -f backend`; disk space |
| GPU not seen | Host `nvidia-smi`; toolkit; rebuild with `docker-compose.gpu.yml` |
| CUDA OOM | `UVICORN_WORKERS=1`, `INFERENCE_CONCURRENCY=1`, larger GPU instance |
| 413 on upload | Raise Nginx `client_max_body_size` and/or `MAX_UPLOAD_BYTES` |
| DB connection errors | `POSTGRES_PASSWORD` must match password in `DATABASE_URL` |
| Permission denied on bind mounts | `chown -R 10001:10001` host paths |

More: [docs/OPERATIONS.md](docs/OPERATIONS.md).

---

## 19. Documentation index

| Document | Contents |
|----------|----------|
| **This README** | Full product + runbook overview |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Compose volumes, migrations, proxy, model cache |
| [docs/AWS_GPU_DEPLOYMENT.md](docs/AWS_GPU_DEPLOYMENT.md) | EC2 GPU deploy steps 1–20 |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Logs, backup/restore, troubleshooting |
| [docs/PRODUCTION_CHECKLIST.md](docs/PRODUCTION_CHECKLIST.md) | Go-live checklist |
| [backend/SECURITY_REPORT.md](backend/SECURITY_REPORT.md) | Phase 5 security findings and fixes |
| [frontend/DESIGN.md](frontend/DESIGN.md) | UI / Figma design notes |

---

## 20. Production checklist (summary)

Before going public:

- [ ] Strong `JWT_SECRET_KEY`; `ALLOW_INSECURE_JWT_DEFAULT` off
- [ ] HTTPS + restricted `CORS_ORIGINS`
- [ ] Postgres not public; prefer RDS for serious production
- [ ] Persistent volumes for DB, images, HF cache
- [ ] Backups tested; secrets not in public archives
- [ ] GPU verified (or CPU fallback accepted knowingly)
- [ ] `UVICORN_WORKERS=1`
- [ ] Log rotation + restart-on-reboot
- [ ] Tests green; Alembic at expected head

Full list: [docs/PRODUCTION_CHECKLIST.md](docs/PRODUCTION_CHECKLIST.md).

---

## Design reference (frontend)

Streamlit UI branding (“Atelier”) references:

https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/Design-Premium-AI-Furniture-UI?fullscreen=1&t=0geU9tEnH2phRuhn-1

---

## License / notes

- Do not commit `.env`, Hugging Face tokens, or user storage.
- First GPU boot can take a long time while models download into the HF cache volume.
- This README is the single overview; use the `docs/` guides for deep deployment and ops detail.
