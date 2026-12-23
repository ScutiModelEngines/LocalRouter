# LocalRouter

LocalRouter routes standard model APIs to local engines and configured connections. It runs on Python 3.12 with [uv](https://docs.astral.sh/uv/).

## Run with Docker

`docker-compose.yml` builds the router and its workers, with optional `ollama` and `bitnet` sidecars, behind one published port `29656`.

- Start the router only: `docker compose up -d --build`
- With Ollama sidecar: `docker compose --profile ollama up -d --build`
- With bitnet.cpp sidecar: `docker compose --profile bitnet up -d --build`
- Both sidecars: `docker compose --profile ollama --profile bitnet up -d --build`
- Everything that runs on a CPU (Ollama, bitnet and every CPU worker): `docker compose --profile cpu up -d --build`
- Everything, with an NVIDIA GPU: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile cpu --profile gpu up -d --build`
- One worker only: `docker compose --profile whisper up -d --build` (profiles `whisper`, `moonshine`, `piper`, `paradee`, `tesseract`, `paddle`; GPU only: `embed`, `rerank`, `kitten2`, `tem`, `audio8`, `ming3`, `sglang`)
- Stop: `docker compose --profile cpu --profile gpu --profile bitnet down`

`run.bat` offers the same as a menu. Copy `.env.example` to `.env` and edit before the first start. Health is `GET /health` on port `29656` without auth.

### Hosting: the same stack on four kinds of machine

The router reads the machine it runs on and refuses what does not fit: a build that needs more memory, a GPU or a CPU flag the host lacks cannot be downloaded (HTTP 409), and the admin Models page shows why. So the same files serve every host.

| Host | Start | What runs |
|---|---|---|
| Server or PC **without** a GPU | `--profile cpu` | Chat and decision through Ollama on the CPU, bitnet, transcription, speech and OCR CPU workers |
| Server or PC **with** an NVIDIA GPU | `-f docker-compose.gpu.yml --profile cpu --profile gpu` | The above, Ollama on the GPU, plus the GPU workers (profile `gpu`) |

Rules and limits:

- **GPU hosts need the NVIDIA driver and Container Toolkit** (Linux), or Docker Desktop with WSL2 and the NVIDIA driver (Windows). Check with `docker run --rm --gpus all python:3.12-slim nvidia-smi`. Without the GPU override, the router sees no GPU and blocks GPU builds.
- **Windows PC memory.** Docker Desktop gives containers the WSL2 VM's memory, by default half of the PC. The router measures that, not the whole PC. Raise it in `%UserProfile%\.wslconfig` (`memory=`) if a build is refused for memory.
- **Ollama on the host instead of in a container** (PC with Ollama already installed): skip the `ollama` profile and set the Ollama URL on the admin Settings page to `http://host.docker.internal:11434`.
- **Several slots share the machine.** The router adds up every filled slot against total memory (and VRAM) and refuses an activation that would not fit.
- **Only one published port**, `29656`. Workers talk to the router over the compose network.
- **Native run without Docker** (development): see "Run without Docker"; workers still run in Docker, and their addresses are set on the Settings page.

### First run with Docker

1. Copy `.env.example` to `.env`.
2. Run `docker compose --profile ollama up -d --build`.
3. Open `http://localhost:29656/health`.
4. The admin page is served by the router at `/`. First-run setup code prints to the router log (`docker compose logs router`).

## Run without Docker

From the project root, with [pnpm](https://pnpm.io/) for the admin page:

```powershell
pnpm --dir frontend install
pnpm --dir frontend build
uv sync
cd src
uv run python -m localrouter
```

In another terminal, run `curl.exe http://127.0.0.1:29656/health`. The server returns `{"status":"ok"}`.

| Environment variable | Default |
| --- | --- |
| `SERVICE_HOST` | `0.0.0.0` |
| `SERVICE_PORT` | `29656` |
| `SERVICE_DATA_DIR` | `data` |
| `SERVICE_MODELS_DIR` | `<data>/models` |
| `SERVICE_CONFIGS_DIR` | `configs/models` |
| `SERVICE_WEB_DIR` | `web` |
| `SERVICE_OLLAMA_URL` | `http://ollama:11434` (initial setting) |

Paths are relative to the project root unless absolute.

## Embeddings and rerank

Both take an API token. Fill the `embedding` or `rerank` slot first.

`POST /v1/embeddings` has the OpenAI shape. With the `embed` worker (NVIDIA GPU, `harrier` or `embeddinggemma2`):

| Field | Meaning |
| --- | --- |
| `input` | A string, an item, or a list of them (at most 2048). |
| `input_type` | `document` (default) or `query`. Use `query` for the search text. |
| `encoding_format` | `float` (default) or `base64` (little-endian float32). |
| `dimensions` | `harrier`: 1024 only. `embeddinggemma2`: 768 (default), 512, 256, 128. |

An item is `{"text", "images", "audio", "videos"}`, media as base64 strings (at most 16 per request), never paths or URLs. Only `embeddinggemma2` takes media. The reply adds `truncated`, the number of inputs cut to fit. An Ollama or connection backend gets the body unchanged, so the fields beyond OpenAI's depend on that backend.

`POST /v1/rerank` takes `{"query", "documents", "top_n"?, "return_documents"?}` (at most 1000 documents) and returns `results` best first, each with `index` and `relevance_score`, plus `usage.total_tokens` and `truncated`. The `rerank` worker (NVIDIA GPU) runs `qwen3-reranker` or `bge-reranker`.

## Admin page

The page is in `frontend/` and builds into `web/`; the Docker image builds it by itself. Open `http://127.0.0.1:29656/`. On first run, the setup code is printed in the router log.

- **Slots:** fill a slot, then press Test to send a sample call (text, audio or image, up to 25 MB; rerank takes a query and one document per line) without an API token. Video and music have no test.
- **Models:** download and delete builds. Speed opens per-model settings: GPU layers, CPU threads, context size and batch size for Ollama chat models, and CPU threads for the Whisper worker. Changes apply the next time the slot loads. Other engines have none.
- **Settings:** the Ollama URL and one address per worker. A blank worker address means `http://worker-<name>:8000`.
- The theme (System, Light, Dark) is in Settings, with a light and dark switch above Sign out. The browser remembers it.

## Claude Code and Codex setup

Create an API token on the admin page (Tokens; it is shown once). The chat slot needs a model that supports tools.

**Claude Code.** The base URL has no `/v1`. Every model name must be `chat`, or background calls get 404.

```powershell
$env:ANTHROPIC_BASE_URL = "http://localhost:29656"
$env:ANTHROPIC_AUTH_TOKEN = "lr_..."
$env:ANTHROPIC_MODEL = "chat"
$env:ANTHROPIC_DEFAULT_OPUS_MODEL = "chat"
$env:ANTHROPIC_DEFAULT_SONNET_MODEL = "chat"
$env:ANTHROPIC_DEFAULT_HAIKU_MODEL = "chat"
claude
```

**Codex.** In `~/.codex/config.toml`, and set `LOCALROUTER_TOKEN` to the token:

```toml
model = "chat"
model_provider = "localrouter"

[model_providers.localrouter]
name = "LocalRouter"
base_url = "http://localhost:29656/v1"
env_key = "LOCALROUTER_TOKEN"
wire_api = "responses"
```

## Deploy

`run.bat` option 4 copies this folder to a server and starts nothing. Put `HOST=user@host` and `DEST=/path/on/server` in `deploy.local.ini` (git-ignored) first.
