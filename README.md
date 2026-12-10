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

Paths are relative to the project root unless absolute. The skeleton serves health and defines the interfaces used by subsequent storage, routing, engine, and API work.
