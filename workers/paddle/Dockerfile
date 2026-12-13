# syntax=docker/dockerfile:1
# LocalRouter PaddleOCR worker: the scuti_ocr_paddle library (CPU) behind the worker contract.
# Build context is the LocalRouter folder (needs workers/common and workers/paddle).
# CPU build only (PP-OCRv5 mobile det + rec): PaddlePaddle and PaddleOCR come in with the library, from PyPI.
# The paddleocr-vl catalog build has no worker image yet; it would need CUDA PaddlePaddle
# and a vLLM model server in one container and has never been tested.
# libgomp1: libpaddle.so needs OpenMP. libgl1 and libglib2.0-0: PaddleX pulls opencv-contrib-python (not headless), which needs them.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY workers/common ./workers/common
COPY workers/paddle ./workers/paddle
RUN uv pip install --system --no-cache ./workers/common ./workers/paddle
ENV PYTHONUNBUFFERED=1 SERVICE_PORT=8000 PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
CMD ["python", "-m", "paddle_worker"]
