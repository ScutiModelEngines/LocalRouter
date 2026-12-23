# LocalRouter

Model router plus its Docker Compose stack.

- Run `uv sync` from this directory, then `cd src` and `uv run python -m localrouter`. Health is `GET /health` on port `29656`.
- Source lives in `src/localrouter/`. Shared contracts live in `core/`, and `app.py` owns application wiring. Model catalog files belong in `configs/models/`.
- The admin page is a Vue 3 app in `frontend/`, with the look and components of `Templates/ConsoleTemplate`; follow the rules of its `AGENTS.md`. In `frontend/`: `pnpm install`, `pnpm build` (type check, writes `web/`, which is not in git), `pnpm dev` (port 29913, needs the router on 29656), tests: `pnpm exec vitest run src/admin.test.ts`.
- Follow the milestone plan's file ownership and shared interfaces. The planner writes and runs tests. Delegated tasks only implement their assigned files and report interface gaps. Do not run Git commands or create commits, branches, or worktrees during these tasks.
- Use Python 3.12, uv, FastAPI, and `httpx.AsyncClient`. Offload SQLite, file and subprocess operations with `asyncio.to_thread`, including calls to the Ollama URL callback from async code.
- Use dependencies already declared in `pyproject.toml`. Keep model libraries out of the router and secrets out of logs, errors and API responses. First-run setup prints its setup code to the local operator log.
- Keep runtime settings in SQLite. Environment variables configure boot paths, the listener and the initial Ollama URL.

## Docker stack

Commands and profiles are in `README.md`, "Run with Docker"; `run.bat` is the menu.

- Only the router publishes a port: `${SERVICE_BIND:-0.0.0.0}:${SERVICE_PORT:-29656}:29656`. Never default or ship `127.0.0.1`; ServiceHub cannot reach loopback-only bindings.
- Every app service has `extra_hosts: ["host.docker.internal:host-gateway"]`.
- Four host kinds must work from the same files: server or PC, each with or without an NVIDIA GPU. A CPU service has its own profile plus `cpu`. A GPU service has its own profile plus `gpu`, and its device reservation goes in `docker-compose.gpu.yml`, never in `docker-compose.yml`, so a host without a GPU never fails to start. A GPU build's catalog file sets `requires.gpu` and `requires.vram_mb`.
- Ports come from the block `29600–29899` (other AI-related projects); `29656` is next free.
- `.env` holds only what no web UI can change: bind address, host port, image version. Do not add runtime settings here.
- No `.env` file may be committed or read by code; `.env.example` lists only boot values with defaults so `.env` is optional where possible.
