"""Llama.cpp engine adapter for LocalRouter. Also serves bitnet.cpp.

A sidecar loads one GGUF, so each `llamacpp` model names its own server in the
catalog (`url`). Modern `llama-server` builds answer `/v1/chat/completions`; the
old bitnet.cpp server (`prompt: "bitnet"` option) gets a rendered prompt and
`/completion`.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator

import httpx

from ..core.errors import BackendBusy, BackendRejected, BackendUnavailable, Invalid
from ..core.interfaces import Backend
from ..core.openai_wire import events_from_openai_sse, to_openai_body
from ..core.records import ModelEntry
from ..core.types import ChatEvent, ChatRequest, Done, TextPart, TextDelta, Usage

from ..progress import Progress

HUB = "https://huggingface.co"
END_OF_TURN = "<|eot_id|>"
CONTEXT = 4096  # the bitnet.cpp server is started with -c 4096
# The shared client times out after 5 s; a CPU model needs far longer for its first token.
TIMEOUT = httpx.Timeout(300.0, connect=10.0)


def _render_bitnet(messages: list[dict[str, Any]]) -> str:
    """`Role: text<|eot_id|>` per message, then `Assistant: ` (the template of
    microsoft/bitnet-b1.58-2B-4T). The GGUF carries no chat template and the
    bitnet.cpp server cannot read one, so the service writes the prompt itself."""
    return "".join(
        f"{m['role'].capitalize()}: {m['content'].strip()}{END_OF_TURN}"
        for m in messages
    ) + "Assistant: "


def _map_status(status: int, label: str) -> Exception:
    """Error mapping as the connection backend: 429/503 busy, 5xx unavailable, other 4xx rejected."""
    if status in (429, 503):
        return BackendBusy(f"{label} is busy ({status})")
    if status >= 500:
        return BackendUnavailable(f"{label} failed with {status}")
    return BackendRejected(status, f"{label} refused the request ({status})")


class LlamaCppBackend:
    """One sidecar. `prompt` None: the server has a chat template and answers
    /v1/chat/completions. `prompt` "bitnet": the service renders the prompt and
    uses /completion."""

    def __init__(self, url: str, prompt: str | None, model_name: str, client: httpx.AsyncClient) -> None:
        self.label = "local:llamacpp"
        self._url = url
        self._prompt = prompt
        self._model = model_name
        self._client = client

    async def chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        """Async iterator yielding ChatEvents from the server."""
        if self._prompt == "bitnet":
            async for event in self._chat_bitnet(request):
                yield event
        else:
            async for event in self._chat_openai(request):
                yield event

    async def count_tokens(self, request: ChatRequest) -> int | None:
        return None

    async def _chat_openai(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        """Chat through /v1/chat/completions, translated by core/openai_wire."""
        body = to_openai_body(request, self._model)
        try:
            async with self._client.stream(
                "POST", f"{self._url}/v1/chat/completions", json=body, timeout=TIMEOUT
            ) as response:
                if response.status_code >= 400:
                    raise _map_status(response.status_code, "llama.cpp")
                async for event in events_from_openai_sse(response.aiter_lines()):
                    yield event
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"llama.cpp connection failed: {error}") from error
        except ValueError as error:
            raise BackendUnavailable(f"llama.cpp sent an unreadable stream: {error}") from error

    async def _chat_bitnet(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        """Chat through /completion with a rendered prompt (bitnet.cpp)."""
        messages: list[dict[str, Any]] = []
        for m in request.messages:
            text = "".join(p.text for p in m.parts if isinstance(p, TextPart))
            messages.append({"role": m.role, "content": text})
        if request.system:
            messages.insert(0, {"role": "system", "content": request.system})
        prompt = _render_bitnet(messages)

        # The server would cut the prompt silently, so measure it first.
        size = 0
        try:
            reply = await self._client.post(f"{self._url}/tokenize", json={"content": prompt}, timeout=TIMEOUT)
            reply.raise_for_status()
            size = len(reply.json().get("tokens", []))
        except (httpx.HTTPError, ValueError):
            pass  # a tokenize failure must not block the attempt

        if size >= CONTEXT:
            raise BackendRejected(400, f"The conversation is {size} tokens; the model reads at most {CONTEXT}")

        max_tokens = request.max_tokens if request.max_tokens is not None else CONTEXT - size
        body: dict[str, Any] = {
            "prompt": prompt,
            "n_predict": min(max_tokens, CONTEXT - size),
            "stream": True,
            # the server runs with --special, so <|eot_id|> is printed and can end the answer
            "stop": [END_OF_TURN, *request.stop],
        }
        if request.temperature is not None:
            body["temperature"] = request.temperature

        finish, usage, stopped = "stop", Usage(), False
        try:
            async with self._client.stream(
                "POST", f"{self._url}/completion", json=body, timeout=TIMEOUT
            ) as response:
                if response.status_code >= 400:
                    raise _map_status(response.status_code, "llama.cpp")
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    try:
                        piece = json.loads(line[5:])
                    except json.JSONDecodeError as error:
                        raise ValueError(f"SSE chunk is not JSON: {error}") from error
                    if text := piece.get("content"):
                        yield TextDelta(text)
                    if piece.get("stop"):
                        stopped = True
                        usage = Usage(piece.get("tokens_evaluated", 0), piece.get("tokens_predicted", 0))
                        finish = "length" if piece.get("stopped_limit") else "stop"
            if not stopped:
                raise ValueError("the stream ended early")
            yield Done(finish, usage)
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"llama.cpp connection failed: {error}") from error
        except ValueError as error:
            raise BackendUnavailable(f"llama.cpp sent an unreadable stream: {error}") from error


class LlamaCppEngine:
    """The `llama-server` sidecars of the `engine: llamacpp` models; GGUF files
    live in one folder shared with them."""

    name = "llamacpp"

    def __init__(self, client: httpx.AsyncClient, models_dir: Path) -> None:
        self._client = client
        self._models_dir = Path(models_dir)

    async def health(self) -> bool:
        # Each model has its own sidecar, so there is no single server to ping;
        # per-model availability surfaces in chat as BackendUnavailable.
        return True

    async def load(self, entry: ModelEntry, quant: str) -> None:
        # Nothing to do: the sidecar keeps its one model in memory for as long as it runs.
        # `backend().chat()` must work without a successful `load` (sidecar may still be starting).
        pass

    async def unload(self, entry: ModelEntry, quant: str) -> None:
        # Nothing to free: the sidecar keeps its one model in memory for as long as it runs.
        pass

    async def downloaded(self) -> set[str]:
        def _scan() -> set[str]:
            if not self._models_dir.is_dir():
                return set()
            return {path.relative_to(self._models_dir).as_posix()
                    for path in self._models_dir.rglob("*.gguf")}
        return await asyncio.to_thread(_scan)

    async def download(self, entry: ModelEntry, quant: str, progress: Progress) -> None:
        ref = entry.options(quant, "llamacpp")["ref"]
        source = entry.source(quant, "llamacpp")
        target = self._models_dir / source

        # Reject a path that leaves the models folder (a crafted `ref` or `repo`).
        resolved_root = self._models_dir.resolve()
        try:
            if not target.resolve().is_relative_to(resolved_root):
                raise Invalid(f"Model path {source!r} leaves the models folder")
        except OSError:
            raise Invalid(f"Model path {source!r} is not a usable path") from None

        await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")

        url = f"{HUB}/{entry.repo}/resolve/main/{ref}"
        await asyncio.to_thread(part.unlink, missing_ok=True)  # chunks are appended
        try:
            async with self._client.stream("GET", url, follow_redirects=True, timeout=TIMEOUT) as response:
                if response.status_code != 200:
                    raise BackendUnavailable(f"HuggingFace returned {response.status_code} for {entry.repo}/{ref}")
                total = int(response.headers.get("Content-Length") or 0) or None
                progress.start(source, total)
                done = 0

                def _write(chunk: bytes) -> int:
                    with part.open("ab") as out:
                        out.write(chunk)
                    return len(chunk)

                async for chunk in response.aiter_bytes(1 << 20):
                    done += await asyncio.to_thread(_write, chunk)
                    progress.set(done)
        except httpx.HTTPError as error:
            await asyncio.to_thread(part.unlink, missing_ok=True)
            raise BackendUnavailable(f"Could not reach HuggingFace: {error}") from error
        except Exception:
            await asyncio.to_thread(part.unlink, missing_ok=True)
            raise
        finally:
            progress.finish()

        await asyncio.to_thread(part.replace, target)

    async def delete(self, entry: ModelEntry, quant: str) -> None:
        """Remove the GGUF file (and a half-finished download). A running sidecar
        keeps its open copy until it restarts."""
        target = self._models_dir / entry.source(quant, "llamacpp")
        part = target.with_name(target.name + ".part")

        def _unlink() -> None:
            target.unlink(missing_ok=True)
            part.unlink(missing_ok=True)

        try:
            await asyncio.to_thread(_unlink)
        except OSError as error:
            raise BackendUnavailable(f"Could not delete the file: {error}") from error

    def backend(self, entry: ModelEntry, quant: str) -> Backend:
        options = entry.options(quant, "llamacpp")
        return LlamaCppBackend(options["url"], options.get("prompt"), entry.name, self._client)
