# syntax=docker/dockerfile:1
# LocalRouter whisper worker: scuti_stt_whisper (CPU) behind the worker contract.
# Build context is the LocalRouter folder (needs workers/common and workers/whisper).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY workers/common ./workers/common
COPY workers/whisper ./workers/whisper
# PyAV wheels bundle ffmpeg, so no system libraries are needed.
RUN uv pip install --system --no-cache ./workers/common ./workers/whisper
ENV PYTHONUNBUFFERED=1 SERVICE_PORT=8000
CMD ["python", "-m", "whisper_worker"]
