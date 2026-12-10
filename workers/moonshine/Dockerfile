# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY workers/common ./workers/common
COPY workers/moonshine ./workers/moonshine
RUN uv pip install --system --no-cache ./workers/common ./workers/moonshine
ENV PYTHONUNBUFFERED=1 SERVICE_PORT=8000
CMD ["python", "-m", "moonshine_worker"]
