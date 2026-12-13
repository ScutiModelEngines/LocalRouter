# LocalRouter

LocalRouter routes standard model APIs to local engines and configured connections. It runs on Python 3.12 with [uv](https://docs.astral.sh/uv/).

From the project root:

```powershell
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

## Admin page

Open `http://127.0.0.1:29656/`. On first run, the setup code is printed in the router log.

- **Slots:** fill a slot, then press Test to send a sample call (text, audio or image, up to 25 MB) without an API token. Video and music have no test.
- **Models:** download and delete builds. Speed opens per-model settings: GPU layers, CPU threads, context size and batch size for Ollama chat models, and CPU threads for the Whisper worker. Changes apply the next time the slot loads. Other engines have none.
- **Settings:** the Ollama URL and one address per worker. A blank worker address means `http://worker-<name>:8000`.
- The theme button (System, Light, Dark) is remembered by the browser.
