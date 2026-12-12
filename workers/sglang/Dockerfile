# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder. GPU worker: reserve an NVIDIA GPU in docker-compose.gpu.yml
# (host driver + NVIDIA Container Toolkit). UNTESTED: the old OCR_SGLang_Model image was never built
# and this worker has never run on a GPU host. Baidu's SGLang build is not on PyPI: its wheel comes
# from the model's Hugging Face repo at build time, as the old Dockerfile did; torch and the CUDA
# kernel wheels come in with the wheel's own dependencies (the cu12x PyPI builds).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH" \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
WORKDIR /app/workers/sglang
COPY workers/common /app/workers/common
COPY workers/sglang/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

# The SGLang wheel and its two companions: fetch the wheel from the model repo, install it with its
# dependency tree, keep the old service's pinned pymupdf and fastokens versions.
RUN uv pip install --python /opt/venv/bin/python --no-cache huggingface-hub
RUN python - <<'PY' > /tmp/wheel.path
from huggingface_hub import hf_hub_download

print(hf_hub_download("baidu/Unlimited-OCR-2", "wheel/sglang-0.5.20.dev13+g75b9b06b02-py3-none-any.whl", local_dir="/opt/wheel"))
PY
RUN uv pip install --python /opt/venv/bin/python --no-cache "$(cat /tmp/wheel.path)" pymupdf==1.27.2.2 fastokens==0.3.2 \
    && rm -f /tmp/wheel.path && rm -rf /opt/wheel

COPY workers/sglang/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "sglang_worker"]
