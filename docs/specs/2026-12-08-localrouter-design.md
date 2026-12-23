# LocalRouter design

Date: 2026-12-08. Status: waiting for review.

## 1. Goal

LocalRouter is a router for local models, in the style of OmniRoute. It offers one port, one token and standard APIs. It runs models itself, or forwards to a connection you add.

Milestone 1 is done when Claude Code, Codex and an OpenAI client can each chat with a local model through LocalRouter.

## 2. Repositories

| Path | Content |
|---|---|
| `AI/ModelEngines/LocalRouter` | Source. Python, FastAPI, `uv`. |
| `AI/ModelEngines/LocalRouter` (root) | Deployment: compose files, `.env.example`, `run.bat`. In `LocalRouterService` until 2026-12-23. |

Host port: `29656`.

Parts are copied from `AI/ModelServices/CNV_Model`: catalog, builds, fit check, hardware probe, downloads, the `ollama` and `llamacpp` adapters and the admin page. `CNV_Model` keeps running until LocalRouter replaces it.

## 3. Slots

There is one slot per type. A slot holds one active model, one build and an ordered list of backends.

Slots: `chat`, `speech`, `transcription`, `embedding`, `image`, `video`, `music`, `decision`, `ocr`.

- The admin picks the model of a slot. The local model of a slot stays loaded.
- Changing the model unloads the old one, then loads the new one.
- A request may name the active model or the slot (`"model": "chat"`). Any other name returns 404 with the active model's name. A request without `model` uses the active model.
- An empty slot returns 503.

## 4. Routes

| Slot | Route | Shape |
|---|---|---|
| chat | `POST /v1/chat/completions` | OpenAI |
| chat | `POST /v1/responses` | OpenAI Responses |
| chat | `POST /v1/messages`, `POST /v1/messages/count_tokens` | Anthropic |
| speech | `POST /v1/audio/speech` | OpenAI |
| transcription | `POST /v1/audio/transcriptions` | OpenAI |
| embedding | `POST /v1/embeddings` | OpenAI |
| image | `POST /v1/images/generations` | OpenAI |
| video | `POST /v1/videos`, `GET /v1/videos/{id}` | OpenAI, async job |
| music | `POST /v1/music`, `GET /v1/music/{id}` | LocalRouter, async job |
| decision | `POST /v1/systemone` | TypeSafe Jev |
| ocr | `POST /v1/ocr` | LocalRouter, shape taken from the `OCR_*` services |

Shared: `GET /v1/models` (active model of each filled slot), `GET /health` (no auth), admin page and `/admin/...` on the same port.

Auth: `Authorization: Bearer <token>` or `x-api-key: <token>`.

### Chat shapes

All three chat shapes translate to one internal chat request and back. Engines only see the internal form. It carries: messages made of typed parts (text, image, tool call, tool result, reasoning), system text, tool definitions, sampling options, maximum output tokens, stream flag. Streaming is a sequence of internal events that each shape renders in its own format.

- `/v1/responses` is stateless. `previous_response_id` returns 422.
- `count_tokens` uses the engine's tokenizer when it has one, else an estimate.
- Claude Code sends Claude model names, also for background calls. Its setup guide must set both the main and the small model to `chat`.

## 5. Parts of the router

| Part | Job |
|---|---|
| API adapters | Translate each public shape to the internal request and back. |
| Slots | Active model, build, backend list per slot. |
| Dispatcher | Try the backends in order. |
| Backends | `local` (an engine in this stack) or `connection` (URL, optional token, remote model name). Same interface. |
| Engine adapters | One per engine protocol. |
| Catalog and builds | JSON model files, quantizations, requirements, downloads. |
| Hardware | Read the machine, decide what may be installed and activated. |
| Store | SQLite: slots, connections, tokens, settings, jobs. |
| Admin page | Slots, models, downloads, connections, tokens, engine status. |

The router imports no model libraries.

## 6. Engines

Each engine family is its own container, switched on with a compose profile. The router talks to it over HTTP and does not control Docker.

**Ready-made servers**, each with its own adapter:

| Engine | Used by | Slot |
|---|---|---|
| `ollama` (0.40.0 or later) | MiniCPM, LFM3, SparkX26, S1-mini, d3, Laya | chat, decision, embedding |
| `llamacpp` | GGUF builds | chat |
| `bitnet` (old `llama-server`) | BitNet | chat |
| `sglang` (GPU) | Unlimited OCR 2 | ocr |

**Workers** wrap libraries that have no server: `whisper`, `moonshine`, `piper`, `paradee`, `kitten2`, `audio8`, `ming3`, `paddle`, `tesseract`, `tem`. There is one container per dependency set, because torch versions differ.

All workers answer one contract, so the router needs one `worker` adapter:

| Call | Purpose |
|---|---|
| `GET /health` | status, loaded build |
| `POST /load` | load a downloaded build from the weights volume |
| `POST /unload` | free memory |
| `POST /run` | one request for the worker's slot |

A new Python model is a new folder in `workers/`, with no router change.

The router downloads weights into a shared volume. Workers only read it. Ollama keeps its own store and is told to pull. Weights download only from the admin Download button, never at startup or on a request. `AI/.cache` is never deleted.

## 7. Hardware gate

The router reads CPU cores, CPU flags, CPU architecture, RAM total and free, free disk, NVIDIA GPU, VRAM and compute capability.

Each build declares its needs: RAM, VRAM, GPU required, CPU flags, disk. GGUF memory may be estimated from the file size.

| Gate | Compared with | Blocks |
|---|---|---|
| Install | total memory, GPU, CPU flags, architecture, free disk | Download (server returns 409) |
| Activate | the sum of all filled slots against total memory, with headroom | putting the build into a slot |

- The admin page shows the reason next to a blocked build.
- The check is per build.
- A value that cannot be read gives a warning and does not block. Only a proven shortfall blocks.
- `connection` backends skip both gates.
- The router sees a GPU only when Docker gives it one. `docker-compose.gpu.yml` is a GPU compose override for GPU machines.

## 8. Errors

| Case | Result |
|---|---|
| Missing or wrong token | 401 |
| Model name not in the slot | 404, names the active model |
| Bad request, or a field the engine cannot do | 422 |
| Slot empty or weights missing | 503 with an admin hint |
| Backend down, timeout, 5xx, busy | try the next backend |
| All backends fail | 502, or 503 when all are busy; lists what failed |
| Backend returns 4xx | pass it to the caller, no fallback |
| Stream breaks after the first token | error event in the stream, no fallback |

- The error body follows the caller's shape.
- The header `X-LocalRouter-Backend` names the backend that answered.
- Startup never fails because an engine is down.

## 9. Settings and security

- Settings and secrets live in SQLite and are edited in the admin page.
- API tokens are hashed. Connection tokens are encrypted with a key file in the data volume.
- The first admin password is set on a first-run page that asks for a setup code from the logs.
- Tokens never appear in logs or error text.
- `.env` holds only values needed before start: host port, image version, bind address.
- ServiceHub: bind `0.0.0.0` by default, `host.docker.internal` extra host, `GET /health` without auth, relative URLs in the page.

## 10. Testing

The planner writes and runs the tests. Delegated models write implementation only.

- Fake backends. No real models or network.
- Cover: the three chat shapes (streaming and tool calls), dispatcher fallback, slot rules, hardware gate, tokens and secrets.
- One smoke test per imported model against the real engine.
- One real client check with Claude Code and Codex.

## 11. Build order

**Milestone 1: core and chat.**

1. Skeleton and shared interfaces (internal request, backend, engine adapter, store). Runs alone.
2. In parallel: store, tokens, first-run setup and encryption; catalog, builds, downloads and hardware gate; slots, dispatcher and connection backend; chat completions adapter; Responses adapter; Anthropic adapter.
3. In parallel: `ollama`, `llamacpp` and `bitnet` engines; admin page; the compose stack.

**Milestone 2: import one slot at a time**, testing each before the next.

1. chat (rest of `CNV_*`, then `STC_S1Mini`)
2. decision (`d3` and `laya` through Ollama)
3. embedding
4. transcription (adds the worker contract and the first workers)
5. speech
6. ocr
7. image
8. music and video (add async jobs)

An old service retires only after its slot passes the smoke test and its callers have moved.

## 12. Not in version 1

- Combos across different models, round-robin or weights.
- Automatic swapping of models on request.
- The router controlling Docker.
- Laya's `/v1/ask`, its strategies and project checkpoints.

## 13. Open points

- Which machine hosts LocalRouter, and whether it has an NVIDIA GPU.
- Ollama `laya` states a 512-token budget per question and truncates longer input. Measure at the decision import.
- Whether `DecisionGateway` stays once the decision slot works.
