# Furniture AI — Phase 6 Deployment Guide

## Production folder structure

```text
hhhhh/
├── .env.example                 # Root secrets / Compose template
├── .gitignore
├── .dockerignore
├── docker-compose.yml           # db, migrate, backend, frontend, optional proxy
├── docker-compose.gpu.yml       # NVIDIA GPU overlay
├── backend/
│   ├── Dockerfile
│   ├── docker-entrypoint.sh     # serve | migrate | alembic
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   └── requirements.txt
├── frontend/
│   ├── Dockerfile
│   ├── app.py
│   └── requirements.txt
├── deploy/
│   ├── nginx/
│   │   ├── nginx.conf
│   │   └── conf.d/app.conf
│   ├── caddy/
│   │   └── Caddyfile
│   └── scripts/
│       ├── backup.sh
│       └── restore.sh
└── docs/
    ├── DEPLOYMENT.md            # this file
    ├── AWS_GPU_DEPLOYMENT.md
    ├── OPERATIONS.md
    └── PRODUCTION_CHECKLIST.md
```

## Architecture

```text
Internet
   |
Reverse Proxy (Nginx / Caddy)   [optional Compose profile: proxy]
   |
Streamlit frontend :8501
   |
FastAPI backend :8000  (single Uvicorn worker + inference semaphore)
   |
PostgreSQL :5432 (private Docker network)
   |
Volumes: postgres_data | user_storage | hf_cache | torch_cache
```

Amazon RDS is recommended later for managed backups/HA; first AWS deploy may keep Postgres in Compose.

## Local Docker (CPU)

```bash
cp .env.example .env
# REQUIRED — placeholder JWT values are rejected by the app:
openssl rand -hex 32
# Paste into JWT_SECRET_KEY=... and set a strong POSTGRES_PASSWORD
# Update DATABASE_URL password to match POSTGRES_PASSWORD

docker compose up -d --build

# Health
curl http://localhost:8000/health
curl http://localhost:8000/ready
# UI
open http://localhost:8501
```

**CPU warning:** Without a GPU, set `FORCE_CPU=true` in `.env`. Diffusion / image-edit inference will be slow and memory-heavy. Prefer the GPU overlay on capable hosts.

## Local Docker (GPU)

```bash
# Host checks
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi

# Build CUDA 12.1 PyTorch wheels + attach GPU
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d

# Confirm torch sees CUDA inside the backend container
docker compose exec backend python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu')"
```

Keep `UVICORN_WORKERS=1`. Each extra worker can load another full model copy into VRAM. Inference concurrency remains controlled by `INFERENCE_CONCURRENCY` (semaphore).

## Frontend → backend networking

Inside Compose, Streamlit must use the **service DNS name**:

```env
BACKEND_URL=http://backend:8000
```

Do not use `http://localhost:8000` inside the frontend container (that points at the frontend container itself).

Browsers only talk to Streamlit (or the reverse proxy). The Streamlit process calls FastAPI server-side.

## Model storage (Hugging Face cache)

| Item | Location |
|------|----------|
| Cache volume | Docker volume `furniture_ai_hf_cache` → `/models/huggingface` |
| Env | `HF_HOME=/models/huggingface` |
| Torch hub | volume `furniture_ai_torch_cache` → `/models/torch` |

- **Build time:** images do **not** download model weights.
- **First start:** backend warm-loads models (`WARM_LOAD_MODELS=true`); expect long first boot and large downloads (tens of GB depending on SD + GGUF edit weights).
- **Disk:** plan **≥ 50–100 GB** free for models + images + Postgres on a GPU box.
- **Token:** set `HUGGINGFACE_TOKEN` in `.env` only when a gated model requires it. Never commit tokens.
- **Permissions:** containers run as UID `10001` (`appuser`). Volumes are created by Compose; if you bind-mount a host path, `chown -R 10001:10001` that path.
- After a successful warm cache you may set `SD_LOCAL_FILES_ONLY=true` to avoid surprise re-downloads.

## Database migrations

Migrations run in a **one-shot** `migrate` service that must complete successfully before `backend` starts (no concurrent upgrade races).

```bash
# Status
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic history

# Apply (also runs automatically on compose up)
docker compose run --rm migrate migrate

# Manual upgrade / downgrade
docker compose run --rm migrate alembic upgrade head
docker compose run --rm migrate alembic downgrade -1
```

Create DB: Compose `db` service creates `POSTGRES_DB` on first volume init. For external RDS, create the database in the RDS console, then point `DATABASE_URL` at it and run `migrate`.

## Persistent user files

| Data | Volume | Container path |
|------|--------|----------------|
| Uploads + generated images | `furniture_ai_user_storage` | `/app/storage` |
| Postgres | `furniture_ai_postgres_data` | `/var/lib/postgresql/data` |

Restarts do not wipe named volumes. See [OPERATIONS.md](OPERATIONS.md) for backup/restore.

## Reverse proxy

```bash
docker compose --profile proxy up -d
# http://localhost  → Streamlit + /api → FastAPI
```

Nginx config: `deploy/nginx/`. Caddy alternative: `deploy/caddy/Caddyfile`.

- WebSocket headers for Streamlit
- `client_max_body_size 25m` for image uploads
- Postgres is not exposed

## Shutdown

```bash
docker compose down          # keep volumes
docker compose down -v       # DESTROYS database, images, model cache — irreversible
```

## Next documents

- [AWS_GPU_DEPLOYMENT.md](AWS_GPU_DEPLOYMENT.md) — EC2 GPU steps
- [OPERATIONS.md](OPERATIONS.md) — logs, backups, troubleshooting
- [PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md) — go-live checklist
