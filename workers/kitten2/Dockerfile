# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder. GPU worker: the cu126 torch wheel brings the CUDA libraries;
# reserve an NVIDIA GPU in docker-compose.gpu.yml (host driver + NVIDIA Container Toolkit).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH" \
    HF_HUB_CACHE=/opt/kitten2/hub
WORKDIR /app/workers/kitten2
COPY workers/common /app/workers/common
COPY workers/kitten2/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

# scuti_tts_kitten2's load needs the kittenml decoder at main. Seed that cache ref from a pinned snapshot.
RUN python - <<'PY'
from pathlib import Path

from huggingface_hub import hf_hub_download

revision = "749d1c1a46eb10492095d68fbcf55691ccf137cd"
decoder = Path(hf_hub_download(
    "ResembleAI/chatterbox-turbo", "s3gen_meanflow.safetensors", revision=revision
))
ref = decoder.parents[2] / "refs" / "main"
ref.parent.mkdir(exist_ok=True)
ref.write_text(revision, encoding="utf-8")
PY
ENV HF_HUB_OFFLINE=1

COPY workers/kitten2/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "kitten2_worker"]
