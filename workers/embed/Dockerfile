# syntax=docker/dockerfile:1
# LocalRouter embed worker: Harrier and Gemma2 embedding libraries behind the worker contract.
# Build context is the LocalRouter folder (needs workers/common and workers/embed).
# Torch and torchvision come from the NVIDIA CUDA 12.6 index; reserve an NVIDIA GPU for CUDA.
# Weights are read from the read-only models volume; the worker downloads nothing.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH" \
    HF_HUB_OFFLINE=1
WORKDIR /app/workers/embed
COPY workers/common /app/workers/common
COPY workers/embed/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache
ENV HF_HUB_OFFLINE=1
COPY workers/embed/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "embed_worker"]
