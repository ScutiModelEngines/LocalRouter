# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder. GPU worker: the cu126 torch wheel brings the CUDA libraries
# (this dominates the image, several GB; the old service image was 17.6 GB with the same wheel);
# reserve an NVIDIA GPU in docker-compose.gpu.yml (host driver + NVIDIA Container Toolkit).
# No soundfile or torchaudio: the processor only needs them to read reference clips, and this
# worker serves built-in voices only (voice "none").
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH"
WORKDIR /app/workers/audio8
COPY workers/common /app/workers/common
COPY workers/audio8/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

COPY workers/audio8/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "audio8_worker"]
