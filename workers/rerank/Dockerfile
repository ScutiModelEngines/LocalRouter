# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH" \
    HF_HUB_OFFLINE=1
WORKDIR /app/workers/rerank
COPY workers/common /app/workers/common
COPY workers/rerank/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

COPY workers/rerank/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "rerank_worker"]
