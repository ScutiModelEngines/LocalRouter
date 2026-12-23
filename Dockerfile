# syntax=docker/dockerfile:1
# The admin page: vite writes it to /app/web. Only that folder reaches the final image.
FROM node:24-slim AS ui
# The version that wrote pnpm-lock.yaml.
RUN npm install --global pnpm@12.16.1
WORKDIR /app/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV SERVICE_WEB_DIR=/app/web PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" SERVICE_HOST=0.0.0.0 PYTHONPATH=/app/src
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY src ./src
COPY configs ./configs
COPY --from=ui /app/web ./web

ENV SERVICE_PORT=29656
EXPOSE 29656
CMD ["python", "-m", "localrouter"]
