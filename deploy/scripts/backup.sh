#!/usr/bin/env bash
# Backup PostgreSQL + user image storage (+ optional .env copy without committing).
# Usage (from repo root, Compose stack running):
#   ./deploy/scripts/backup.sh [backup_dir]

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKUP_ROOT="${1:-${ROOT_DIR}/backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${BACKUP_ROOT}/${STAMP}"

mkdir -p "${DEST}"

echo "[backup] Destination: ${DEST}"

# Load DB credentials from .env if present
if [[ -f "${ROOT_DIR}/.env" ]]; then
  # shellcheck disable=SC1091
  set -a
  # Only export safe keys we need
  POSTGRES_USER="$(grep -E '^POSTGRES_USER=' "${ROOT_DIR}/.env" | cut -d= -f2- | tr -d '\r')"
  POSTGRES_DB="$(grep -E '^POSTGRES_DB=' "${ROOT_DIR}/.env" | cut -d= -f2- | tr -d '\r')"
  set +a
fi
POSTGRES_USER="${POSTGRES_USER:-app_user}"
POSTGRES_DB="${POSTGRES_DB:-app_db}"

echo "[backup] Dumping PostgreSQL (${POSTGRES_DB})..."
docker compose -f "${ROOT_DIR}/docker-compose.yml" exec -T db \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --no-owner --format=custom \
  > "${DEST}/postgres.dump"

echo "[backup] Archiving user storage volume..."
docker run --rm \
  -v furniture_ai_user_storage:/data:ro \
  -v "${DEST}:/backup" \
  alpine:3.20 \
  tar czf /backup/user_storage.tar.gz -C /data .

# Copy env template reminder — do NOT upload real .env to public storage
if [[ -f "${ROOT_DIR}/.env" ]]; then
  echo "[backup] Writing .env.checklist (keys only, no values)..."
  grep -E '^[A-Z0-9_]+=' "${ROOT_DIR}/.env" | cut -d= -f1 | sort > "${DEST}/env_keys.txt"
  echo "Store the real .env in a secrets manager — not in public backups." > "${DEST}/ENV_README.txt"
fi

echo "[backup] Writing manifest..."
{
  echo "timestamp=${STAMP}"
  echo "postgres_dump=postgres.dump"
  echo "user_storage=user_storage.tar.gz"
  echo "note=HF model cache is large; back up separately if offline restore is required"
} > "${DEST}/MANIFEST.txt"

echo "[backup] Done."
ls -lh "${DEST}"
