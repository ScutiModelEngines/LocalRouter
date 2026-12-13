# syntax=docker/dockerfile:1
# LocalRouter paradee worker: scuti_tts_paradee (CPU) behind the worker contract.
# Build context is the LocalRouter folder (needs workers/common and workers/paradee).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY workers/common ./workers/common
COPY workers/paradee ./workers/paradee
RUN uv pip install --system --no-cache ./workers/common ./workers/paradee
ENV PYTHONUNBUFFERED=1 SERVICE_PORT=8000
CMD ["python", "-m", "paradee_worker"]
