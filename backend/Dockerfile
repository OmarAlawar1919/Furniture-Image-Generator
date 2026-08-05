# syntax=docker/dockerfile:1
#
# Furniture AI — FastAPI backend
#
# Build args:
#   TORCH_INDEX_URL  PyTorch wheel index
#     CPU (default, smaller): https://download.pytorch.org/whl/cpu
#     CUDA 12.1 (GPU hosts):  https://download.pytorch.org/whl/cu121
#
# Models are NOT downloaded at build time. They are fetched on first start
# into the HF_HOME volume (/models/huggingface).

ARG PYTHON_VERSION=3.10

FROM python:${PYTHON_VERSION}-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/models/huggingface \
    TRANSFORMERS_CACHE=/models/huggingface \
    HUGGINGFACE_HUB_CACHE=/models/huggingface \
    TORCH_HOME=/models/torch

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        ca-certificates \
        libglib2.0-0 \
        libgl1 \
        libgomp1 \
        tini \
    && rm -rf /var/lib/apt/lists/*

# --- dependencies ---
FROM base AS deps

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

COPY requirements.txt /app/requirements.txt

# Install torch from the selected index first, then the rest of the stack.
# This avoids pulling an unintended CUDA wheel on CPU-only builds.
RUN pip install --upgrade pip \
    && pip install torch --index-url "${TORCH_INDEX_URL}" \
    && pip install -r /app/requirements.txt

# --- runtime ---
FROM base AS runtime

COPY --from=deps /usr/local/lib/python3.10/site-packages /usr/local/lib/python3.10/site-packages
COPY --from=deps /usr/local/bin /usr/local/bin

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/storage /models/huggingface /models/torch \
    && chown -R appuser:appuser /app /models

COPY --chown=appuser:appuser docker-entrypoint.sh /app/docker-entrypoint.sh
COPY --chown=appuser:appuser alembic.ini /app/alembic.ini
COPY --chown=appuser:appuser alembic /app/alembic
COPY --chown=appuser:appuser app /app/app

RUN chmod +x /app/docker-entrypoint.sh

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/docker-entrypoint.sh"]
CMD ["serve"]
