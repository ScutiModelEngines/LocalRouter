# LocalRouter

- Run `uv sync` from this directory, then `cd src` and `uv run python -m localrouter`. Health is `GET /health` on port `29656`.
- Source lives in `src/localrouter/`. Shared contracts live in `core/`, and `app.py` owns application wiring. Model catalog files belong in `configs/models/` and admin assets in `web/` at project root.
- Follow the milestone plan's file ownership and shared interfaces. The planner writes and runs tests. Delegated tasks only implement their assigned files and report interface gaps. Do not run Git commands or create commits, branches, or worktrees during these tasks.
- Use Python 3.12, uv, FastAPI, and `httpx.AsyncClient`. Offload SQLite, file and subprocess operations with `asyncio.to_thread`, including calls to the Ollama URL callback from async code.
- Use dependencies already declared in `pyproject.toml`. Keep model libraries out of the router and secrets out of logs, errors and API responses. First-run setup prints its setup code to the local operator log.
- Keep runtime settings in SQLite. Environment variables configure boot paths, the listener and the initial Ollama URL.
