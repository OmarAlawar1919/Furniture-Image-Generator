# Production checklist — Furniture AI

Use before exposing the stack beyond a private network.

## Secrets and auth

- [ ] `JWT_SECRET_KEY` is `openssl rand -hex 32` (or equivalent ≥32 chars)
- [ ] `ALLOW_INSECURE_JWT_DEFAULT` is **false** / unset
- [ ] `POSTGRES_PASSWORD` is strong and matches `DATABASE_URL`
- [ ] `.env` mode `600`, not committed to git
- [ ] No real Hugging Face tokens in the repository
- [ ] Password hashing remains Argon2 (no plaintext)

## TLS and network

- [ ] HTTPS terminated (Caddy / Nginx / ALB)
- [ ] HTTP redirects to HTTPS in production
- [ ] `CORS_ORIGINS` restricted to real frontend origins
- [ ] Security group: SSH from trusted IP only
- [ ] Security group: only 80/443 public (not 5432, prefer not 8000/8501)
- [ ] PostgreSQL not published to the internet

## Data durability

- [ ] Named volumes for Postgres, user storage, HF cache
- [ ] Backup script tested (`deploy/scripts/backup.sh`)
- [ ] Restore drill completed at least once
- [ ] Secrets excluded from public backup locations
- [ ] (Recommended) Amazon RDS with automated backups for production DB

## Models and GPU

- [ ] HF cache volume mounted at `/models/huggingface`
- [ ] First-start download completed; `/ready` returns ready
- [ ] Disk headroom ≥ 50–100 GB for models + data
- [ ] `nvidia-smi` OK on host
- [ ] `docker run --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi` OK
- [ ] Backend sees `torch.cuda.is_available() == True` (or CPU fallback accepted with warning)
- [ ] `UVICORN_WORKERS=1`
- [ ] `INFERENCE_CONCURRENCY` set intentionally (usually 1)

## Application hardening

- [ ] `LOAD_AI_MODELS=true` in real deploy (or documented false for API-only)
- [ ] Rate limits configured for login/signup/generate
- [ ] `MAX_UPLOAD_BYTES` aligned with proxy body size
- [ ] Storage paths owned by container user (UID 10001) if bind-mounted
- [ ] Debug mode off (`DEBUG` / stack traces not exposed)

## Operations

- [ ] Docker log rotation configured
- [ ] `restart: unless-stopped` (or systemd unit) verified after reboot
- [ ] Monitoring/alerting on `/health`, disk, GPU memory (CloudWatch / Grafana)
- [ ] Alembic `current` shows expected head revision
- [ ] Automated tests run in CI (`LOAD_AI_MODELS=false`, mocked models):

```bash
cd backend && LOAD_AI_MODELS=false JWT_SECRET_KEY=$(openssl rand -hex 32) pytest tests/ -q
cd frontend && pytest tests/ -q
```

- [ ] Runbook reviewed: [OPERATIONS.md](OPERATIONS.md), [AWS_GPU_DEPLOYMENT.md](AWS_GPU_DEPLOYMENT.md)

## Final smoke test

- [ ] Sign up / login
- [ ] Create conversation; generate with mock or real model
- [ ] Upload image; confirm asset fetch requires auth
- [ ] Second user cannot access first user’s conversation/asset
- [ ] Restart stack; history and images still present
