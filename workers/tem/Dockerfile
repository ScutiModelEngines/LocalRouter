# syntax=docker/dockerfile:1
# Build context is the LocalRouter folder. GPU worker: the cu126 torch wheel brings the CUDA libraries;
# reserve an NVIDIA GPU in docker-compose.gpu.yml (host driver + NVIDIA Container Toolkit).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 SERVICE_PORT=8000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH="/opt/venv/bin:$PATH"
WORKDIR /app/workers/tem
COPY workers/common /app/workers/common
COPY workers/tem/pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache

# Vendor the TEM model code (github.com/int-lee/TEM) into the image at a pinned
# commit, checked by SHA-256. The code has no upstream license, so it is never
# copied into the LocalRouter repository and never fetched at run time.
# Pin: tem.py of commit 7e28035f522882e7acf0aed6d04f65604945e41f,
# sha256 6de9611ef395fd8e8995a41477215271934d61938835dacd0966132417b6124f
# (the same pin tools/fetch_tem.py of the old IMG_TEM_Model service uses).
RUN python - <<'PY'
import hashlib
import urllib.request
from pathlib import Path

commit = "7e28035f522882e7acf0aed6d04f65604945e41f"
pinned = "6de9611ef395fd8e8995a41477215271934d61938835dacd0966132417b6124f"
url = f"https://raw.githubusercontent.com/int-lee/TEM/{commit}/tem.py"
with urllib.request.urlopen(url, timeout=60) as reply:
    data = reply.read()
digest = hashlib.sha256(data).hexdigest()
if digest != pinned:
    raise SystemExit(f"tem.py does not match the pinned SHA-256 ({digest}); build stopped")
target = Path("/app/_tem_code/tem.py")
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(data)
print(f"vendored tem.py ok (commit {commit[:8]})")
PY

COPY workers/tem/src ./src
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-cache .
CMD ["python", "-m", "tem_worker"]
