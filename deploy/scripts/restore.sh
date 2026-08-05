#!/usr/bin/env bash
# Restore PostgreSQL + user storage from a backup directory created by backup.sh
# Usage:
#   ./deploy/scripts/restore.sh backups/20260101T120000Z
#
# WARNING: Overwrites the live database and user_storage volume.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="${1:?Usage: restore.sh <backup_directory>}"

if [[ ! -f "${SRC}/postgres.dump" ]]; then
  echo "Missing ${SRC}/postgres.dump" >&2
  exit 1
fi

POSTGRES_USER="${POSTGRES_USER:-app_user}"
POSTGRES_DB="${POSTGRES_DB:-app_db}"
if [[ -f "${ROOT_DIR}/.env" ]]; then
  POSTGRES_USER="$(grep -E '^POSTGRES_USER=' "${ROOT_DIR}/.env" | cut -d= -f2- | tr -d '\r')"
  POSTGRES_DB="$(grep -E '^POSTGRES_DB=' "${ROOT_DIR}/.env" | cut -d= -f2- | tr -d '\r')"
fi

echo "[restore] Restoring PostgreSQL into ${POSTGRES_DB}..."
docker compose -f "${ROOT_DIR}/docker-compose.yml" exec -T db \
  pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists --no-owner \
  < "${SRC}/postgres.dump"

if [[ -f "${SRC}/user_storage.tar.gz" ]]; then
  echo "[restore] Restoring user_storage volume..."
  docker run --rm \
    -v furniture_ai_user_storage:/data \
    -v "$(cd "${SRC}" && pwd):/backup:ro" \
    alpine:3.20 \
    sh -c "rm -rf /data/* /data/.[!.]* 2>/dev/null; tar xzf /backup/user_storage.tar.gz -C /data"
fi

echo "[restore] Restarting backend/frontend..."
docker compose -f "${ROOT_DIR}/docker-compose.yml" restart backend frontend

echo "[restore] Done. Verify /health and login."
