# configs

`models/<name>.json` is one model. The file name must equal `name`. The service reads the folder at startup; restart after a change.

| Field | Meaning |
|---|---|
| `name` | The value of the `model` field in `POST /v1/chat`. Must equal the file name. |
| `title` | The label on the admin page. |
| `slot` | Which slot this model serves: `chat`, `decision`, `embedding`, `rerank`, etc. |
| `repo` | HuggingFace repository of the GGUF files. May be empty when `model` is set on all ollama builds. |
| `capabilities` | Any of `tools`, `thinking`, `vision`. A request that uses one the model lacks gets 422. |
| `builds` | The builds listed under the model on the admin page, original or quantized: `quant`, `file_mb`, `note`, `requires` (optional), and `engines`. |

`engines` is an object per build: each key is an engine that can run that build, with the options that engine needs. The catalog only lists them; the user picks which one runs (admin page, or `engine` in a request). The first one listed is used until the user picks.

## Engines

| Engine | Options | Runs on |
|---|---|---|
| `ollama` | none (`{}`); optional `model` (Ollama model name, `hf.co/<repo>:<quant>` by default), `renderer`, `parser`: Ollama's built-in names | The build through your Ollama server |
| `llamacpp` | `ref` (the GGUF file name in repo), `url` (the `llama-server` sidecar), optional `prompt` (`"bitnet"` for servers without a chat template), optional `cpu` (a CPU flag the build needs, e.g. `"avx2"`) | The file through that sidecar |

## Builds

Each build row contains:
- `quant`: the quantization name (e.g., `Q4_K_M`, `i2_s`)
- `file_mb`: stored file size in MB (replaced by live Hub size on refresh)
- `note`: human-readable description
- `requires`: optional memory/VRAM requirements that override the estimate
- `engines`: `{<engine_name>: {<options>}}`

## Sidecar URLs

The `llamacpp` `url` option points to the sidecar that holds the model:
- `http://bitnet:8080` for the bitnet sidecar
- Other sidecars are configured via Docker compose

## Adding new models

1. Add a JSON file in `models/`.
2. Restart LocalRouter (or change config via admin page).
3. On the admin Models page, click Download, pick quantization and engine.
4. When download completes, set the model for the slot on the Slots page.