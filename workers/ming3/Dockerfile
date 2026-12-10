# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder. GPU worker: the cu124 torch wheel brings the CUDA libraries;
# reserve an NVIDIA GPU in docker-compose.gpu.yml (host driver + NVIDIA Container Toolkit).
# Note: the Docker build is unverified until run (per old service's AGENTS.md).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH" \
    HF_HUB_CACHE=/opt/ming3/hub
RUN apt-get update && apt-get install -y --no-install-recommends libsndfile1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/workers/ming3
COPY workers/common /app/workers/common
COPY workers/ming3/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

# Install the worker package
COPY workers/ming3/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "ming3_worker"]