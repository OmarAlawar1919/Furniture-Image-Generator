#!/bin/sh
# Backend container entrypoint.
#
# Modes (first argument):
#   serve     — run Uvicorn with a single worker (default; required for GPU)
#   migrate   — run Alembic upgrade head, then exit (used by compose migrate service)
#   alembic   — pass remaining args to alembic (e.g. current, history, downgrade)
#
# Migrations are intentionally NOT run on every "serve" start to avoid races
# when multiple replicas start together. Compose runs a one-shot migrate job.

set -eu

MODE="${1:-serve}"
if [ "$#" -gt 0 ]; then
  shift
fi

cd /app

case "$MODE" in
  migrate)
    echo "[entrypoint] Running Alembic migrations (upgrade head)..."
    exec alembic upgrade head
    ;;
  alembic)
    echo "[entrypoint] alembic $*"
    exec alembic "$@"
    ;;
  serve)
    WORKERS="${UVICORN_WORKERS:-1}"
    if [ "$WORKERS" != "1" ]; then
      echo "[entrypoint] WARNING: UVICORN_WORKERS=$WORKERS — each worker may duplicate model VRAM. Prefer 1."
    fi
    if [ "${FORCE_CPU:-false}" = "true" ] || [ "${FORCE_CPU:-0}" = "1" ]; then
      echo "[entrypoint] FORCE_CPU is set — inference will run on CPU (slow for diffusion models)."
    fi
    echo "[entrypoint] Starting Uvicorn (workers=${WORKERS})..."
    exec uvicorn app.main:app \
      --host 0.0.0.0 \
      --port 8000 \
      --workers "${WORKERS}" \
      --proxy-headers \
      --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-*}"
    ;;
  *)
    echo "[entrypoint] Executing custom command: $MODE $*"
    exec "$MODE" "$@"
    ;;
esac
