# Operations — logs, backups, troubleshooting

## Startup / shutdown

```bash
# CPU / default
docker compose up -d --build
docker compose down

# GPU
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml down

# Include Nginx proxy
docker compose --profile proxy up -d
```

## Logs

```bash
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f db
docker compose logs -f migrate
docker compose logs -f proxy   # if profile proxy is active

# Last 200 lines
docker compose logs --tail=200 backend
```

## Restart

```bash
docker compose restart backend
docker compose restart frontend
docker compose restart db

# Full stack
docker compose down && docker compose up -d
# GPU:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml down
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

## Health

```bash
docker compose ps
curl -sS http://localhost:8000/health
curl -sS http://localhost:8000/ready
curl -sS http://localhost:8501/_stcore/health
docker inspect --format='{{.State.Health.Status}}' $(docker compose ps -q backend)
```

## Storage / GPU / cache usage

```bash
# Docker disk
docker system df
docker volume ls
docker volume inspect furniture_ai_user_storage furniture_ai_hf_cache furniture_ai_postgres_data

# Host disk
df -h

# GPU memory (host)
nvidia-smi

# Model cache size inside volume
docker run --rm -v furniture_ai_hf_cache:/models/huggingface alpine:3.20 du -sh /models/huggingface

# User images
docker run --rm -v furniture_ai_user_storage:/app/storage alpine:3.20 du -sh /app/storage
```

## Migrations

```bash
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic history
docker compose run --rm migrate alembic upgrade head
docker compose run --rm migrate alembic downgrade -1   # only when intentional
```

## Backup

```bash
chmod +x deploy/scripts/*.sh
./deploy/scripts/backup.sh
# Creates backups/<timestamp>/{postgres.dump,user_storage.tar.gz,env_keys.txt}
```

**Do not** store live `.env` secrets in public S3 buckets or git. Keep secrets in AWS Secrets Manager / SSM Parameter Store.

Optional: snapshot the HF cache volume separately if you need offline cold-start without re-download (large).

```bash
docker run --rm \
  -v furniture_ai_hf_cache:/data:ro \
  -v "$PWD/backups:/backup" \
  alpine:3.20 tar czf /backup/hf_cache.tar.gz -C /data .
```

## Restore

```bash
./deploy/scripts/restore.sh backups/<timestamp>
```

Restores overwrite the live DB and `user_storage` volume. Re-apply secrets from your secret store into `.env` before starting.

## Troubleshooting

### Backend exits on start: JWT_SECRET_KEY

Placeholder secrets containing `replace-with` / `change-me` are rejected. Generate:

```bash
openssl rand -hex 32
```

Set `ALLOW_INSECURE_JWT_DEFAULT=true` only for ephemeral local tests — never in production.

### `/ready` returns 503

Models still downloading or failed to load. Check:

```bash
docker compose logs -f backend
```

Confirm disk space, `HUGGINGFACE_TOKEN` for gated assets, and GPU/CPU memory.

### Frontend cannot reach backend

Inside the frontend container `BACKEND_URL` must be `http://backend:8000`, not `localhost`.

```bash
docker compose exec frontend printenv BACKEND_URL
docker compose exec frontend curl -sS http://backend:8000/health
```

### GPU not visible in container

```bash
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi
# Rebuild with gpu overlay (cu121 wheels)
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build --no-cache backend
```

### Out of VRAM / CUDA OOM

- Ensure `UVICORN_WORKERS=1`
- Lower `INFERENCE_CONCURRENCY` to `1`
- Enable `EDIT_ENABLE_CPU_OFFLOAD=true` (default)
- Use a larger GPU instance

### Postgres connection errors

```bash
docker compose ps db
docker compose logs db
docker compose exec db pg_isready -U app_user -d app_db
```

Confirm `DATABASE_URL` password matches `POSTGRES_PASSWORD`.

### Permission errors on bind mounts

Containers use UID **10001**. For host bind mounts:

```bash
sudo chown -R 10001:10001 /path/to/storage /path/to/hf_cache
```

### Upload / 413 errors behind Nginx

`client_max_body_size` is `25m` in `deploy/nginx/nginx.conf`. Raise it if you increase `MAX_UPLOAD_BYTES`.

### Migration race / failed migrate

Backend will not start until `migrate` exits 0. Fix the migration, then:

```bash
docker compose run --rm migrate migrate
docker compose up -d backend
```

## Log rotation

Docker JSON logs can grow. Configure `/etc/docker/daemon.json`:

```json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "50m",
    "max-file": "5"
  }
}
```

```bash
sudo systemctl restart docker
```
