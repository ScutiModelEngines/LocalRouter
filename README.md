# LocalRouter

LocalRouter routes standard model APIs to local engines and configured connections. It runs on Python 3.12 with [uv](https://docs.astral.sh/uv/).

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
