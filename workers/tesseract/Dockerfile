# syntax=docker/dockerfile:1
# Build from LocalRouter so both worker packages are in the context.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY workers/common ./workers/common
COPY workers/tesseract ./workers/tesseract
RUN uv pip install --system --no-cache ./workers/common ./workers/tesseract
ENV PYTHONUNBUFFERED=1 SERVICE_PORT=8000
CMD ["python", "-m", "tesseract_worker"]
