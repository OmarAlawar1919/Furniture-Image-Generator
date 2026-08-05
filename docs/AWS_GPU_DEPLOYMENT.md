# AWS EC2 GPU Deployment Guide

Target architecture for the first production deployment:

```text
Internet
   |
Security Group (22 from your IP, 80/443 public)
   |
EC2 (GPU) + Nginx/Caddy
   |
Streamlit frontend  |  FastAPI backend (1 worker, GPU)
   |
PostgreSQL in Docker Compose  (or Amazon RDS later)
   |
EBS volumes / Docker named volumes (DB, storage, HF cache)
```

**Recommendation:** After the first successful deploy, move PostgreSQL to **Amazon RDS** (Multi-AZ, automated backups) and keep GPU inference on EC2. RDS is not required for day-one Compose deploys.

Compatible stack notes:

- PyTorch CUDA **12.1** wheels (`cu121`) as used by `docker-compose.gpu.yml`
- Verify host driver ≥ CUDA 12.x compatible (Driver 525+ typically)
- AMI: **Ubuntu 22.04 LTS** Deep Learning AMI (GPU PyTorch) *or* stock Ubuntu 22.04 + NVIDIA drivers

---

## 1. Create the EC2 instance

1. AWS Console → EC2 → Launch instance.
2. Name: `furniture-ai-gpu`.
3. Region: choose one with GPU instance availability.

## 2. Select a GPU-compatible instance type

Examples (pick based on VRAM needs; Qwen Image Edit + SD need substantial VRAM):

| Type | Notes |
|------|--------|
| `g4dn.xlarge` | T4 16 GB — minimum for lighter configs |
| `g5.xlarge` / `g5.2xlarge` | A10G 24 GB — better for edit + SD |
| `g6.xlarge` | L4 — newer generation where available |

Prefer **≥ 24 GB VRAM** if loading Stable Diffusion + Qwen-Image-Edit together.

## 3. Choose Ubuntu or NVIDIA-compatible AMI

- **Ubuntu Server 22.04 LTS** (then install drivers), or
- **Deep Learning OSS Nvidia Driver AMI GPU PyTorch** (Ubuntu) — drivers often preinstalled.

## 4. Configure storage

- Root volume: **≥ 200 GB gp3** (OS + Docker images + HF cache + user files).
- Optionally attach a second EBS volume for `/var/lib/docker` or bind-mounted model cache.
- Enable **Delete on termination = false** for data volumes if you need persistence across instance replace.

## 5–7. Security group

Create SG `furniture-ai-sg`:

| Direction | Port | Source | Purpose |
|-----------|------|--------|---------|
| Inbound | 22 | **Your IP /32 only** | SSH |
| Inbound | 80 | 0.0.0.0/0 (or CloudFront) | HTTP |
| Inbound | 443 | 0.0.0.0/0 | HTTPS |
| Outbound | all | 0.0.0.0/0 | Updates, HF downloads |

**Do not open:**

- `5432` (PostgreSQL)
- `8000` / `8501` publicly if Nginx terminates on 80/443 (prefer proxy-only)

If you temporarily open `8501`/`8000` for debugging, restrict to your IP and close afterward.

## 8. Install Docker

SSH in:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker "$USER"
newgrp docker
docker version
```

## 9. Install NVIDIA drivers (if not preinstalled)

```bash
ubuntu-drivers devices
sudo apt-get install -y nvidia-driver-535   # or newer recommended by ubuntu-drivers
sudo reboot
nvidia-smi
```

## 10. Install NVIDIA Container Toolkit

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
  sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker

# Verify GPU inside a container (CUDA 12.1 base — matches project torch cu121)
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi
```

## 11. Clone or upload the project

```bash
sudo mkdir -p /opt/furniture-ai
sudo chown "$USER":"$USER" /opt/furniture-ai
cd /opt/furniture-ai
git clone <YOUR_REPO_URL> .
# or: rsync / scp the project tree
```

## 12. Create the production `.env`

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Set at minimum:

```env
POSTGRES_PASSWORD=<strong-random>
DATABASE_URL=postgresql+psycopg://app_user:<strong-random>@db:5432/app_db
JWT_SECRET_KEY=<output of: openssl rand -hex 32>
ALLOW_INSECURE_JWT_DEFAULT=false
FORCE_CPU=false
UVICORN_WORKERS=1
BACKEND_URL=http://backend:8000
CORS_ORIGINS=https://your.domain
HUGGINGFACE_TOKEN=   # only if needed
```

If using RDS instead of Compose Postgres:

```env
DATABASE_URL=postgresql+psycopg://app_user:PASSWORD@your-rds.region.rds.amazonaws.com:5432/app_db
```

Then remove/disable the `db` service dependency or keep Compose but point `DATABASE_URL` at RDS (and skip local `db` — adjust compose accordingly).

## 13. Start Docker Compose (GPU)

```bash
cd /opt/furniture-ai
docker compose -f docker-compose.yml -f docker-compose.gpu.yml build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d

# With reverse proxy on 80:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile proxy up -d
```

First boot downloads models into `furniture_ai_hf_cache` — can take a long time.

## 14. Run / verify Alembic migrations

Compose runs `migrate` automatically before backend. Check:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm migrate alembic current
docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm migrate alembic history
```

## 15. Verify backend health

```bash
curl -sS http://127.0.0.1:8000/health
curl -sS http://127.0.0.1:8000/ready
# Expect models_ready true once warm load finishes (may be 503 until then)
```

## 16. Verify Streamlit

```bash
curl -sS http://127.0.0.1:8501/_stcore/health
# Browser: http://<EC2-public-DNS>:8501  (or via Nginx on :80)
```

## 17. Verify GPU access

```bash
nvidia-smi
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec backend \
  python -c "import torch; print('cuda', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'n/a')"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml exec backend nvidia-smi || true
```

If CUDA is false: confirm toolkit, `--gpus`, and that the image was built with `cu121` (gpu compose file).

## 18. Restart after reboot

Docker `restart: unless-stopped` brings services back after reboot **if Docker starts on boot**:

```bash
sudo systemctl enable docker
sudo systemctl enable nvidia-persistenced   # if available
# Reboot test:
sudo reboot
# After login:
docker compose -f /opt/furniture-ai/docker-compose.yml -f /opt/furniture-ai/docker-compose.gpu.yml ps
```

Optional systemd unit:

```ini
# /etc/systemd/system/furniture-ai.service
[Unit]
Description=Furniture AI Compose stack
Requires=docker.service
After=docker.service nvidia-persistenced.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/furniture-ai
ExecStart=/usr/bin/docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile proxy up -d
ExecStop=/usr/bin/docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile proxy down
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now furniture-ai.service
```

## 19. Viewing logs

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f backend
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f frontend
docker compose -f docker-compose.yml -f docker-compose.gpu.yml logs -f db
```

## 20. Updating the application safely

```bash
cd /opt/furniture-ai
git pull   # or upload new artifacts

# Backup first
./deploy/scripts/backup.sh

docker compose -f docker-compose.yml -f docker-compose.gpu.yml build backend frontend
# migrate runs as a one-shot dependency on up
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d

docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm migrate alembic current
curl -sS http://127.0.0.1:8000/health
```

Roll back app code with `git checkout <previous>` and rebuild. Roll back DB only with a tested `alembic downgrade` or restore from `backup.sh` dump.

## RDS (later hardening)

1. Create RDS PostgreSQL 16 in a private subnet.
2. Security group: allow `5432` **only** from the EC2 instance SG.
3. Point `DATABASE_URL` at RDS.
4. Run migrate once against RDS.
5. Remove Compose `db` service from the production compose file or stop using it.

## HTTPS

- Prefer Caddy automatic HTTPS (`deploy/caddy/Caddyfile`) or Nginx + Let’s Encrypt (`certbot`) / ACM certificate on an ALB.
- Point DNS A/AAAA to the instance (or ALB).
- Set `CORS_ORIGINS` to your HTTPS origin.
