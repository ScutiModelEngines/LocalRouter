"""Ollama engine adapter: chat through /api/chat, weights through /api/pull.

Ported from CNV_Model/src/adapters/ollama.py to async httpx behind the
EngineAdapter and Backend protocols. The Ollama URL comes from a callback that
reads SQLite, so it is resolved through `asyncio.to_thread` in every method.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import quote

import httpx

from ..core.errors import (
    BackendBusy,
    BackendRejected,
    BackendUnavailable,
    Invalid,
    RouterError,
)
from ..core.interfaces import Backend
from ..core.records import ModelEntry
from ..core.types import (
    ChatEvent,
    ChatRequest,
    Done,
    ImagePart,
    ReasoningDelta,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolResultPart,
    Usage,
)
from ..progress import Progress


class OllamaPullError(Exception):
    """A pull stream reported an error; the message is safe to show."""


class _ThinkSplitter:
    """Split `<think>...</think>` out of streamed content across chunk boundaries.

    Reasoning models may write their thinking into `content` when Ollama does not
    separate it; inside the tags is ReasoningDelta, outside is TextDelta.
    """

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self._inside = False
        self._buffer = ""

    def feed(self, text: str) -> list[tuple[str, bool]]:
        """Consume a content chunk; returns (text, is_reasoning) pieces."""
        self._buffer += text
        pieces: list[tuple[str, bool]] = []
        while True:
            if self._inside:
                end = self._buffer.find(self.CLOSE)
                if end != -1:
                    if end:
                        pieces.append((self._buffer[:end], True))
                    self._buffer = self._buffer[end + len(self.CLOSE):]
                    self._inside = False
                    continue
                return self._emit(pieces, True, len(self.CLOSE) - 1)
            start = self._buffer.find(self.OPEN)
            if start != -1:
                if start:
                    pieces.append((self._buffer[:start], False))
                self._buffer = self._buffer[start + len(self.OPEN):]
                self._inside = True
                continue
            return self._emit(pieces, False, len(self.OPEN) - 1)

    def flush(self) -> list[tuple[str, bool]]:
        """Everything still held at end of stream."""
        rest, self._buffer = self._buffer, ""
        return [(rest, self._inside)] if rest else []

    def _emit(self, pieces: list[tuple[str, bool]], reasoning: bool, hold: int) -> list[tuple[str, bool]]:
        """Emit all but a short tail that may hold a partial tag."""
        keep = min(len(self._buffer), hold)
        emit, self._buffer = self._buffer[:len(self._buffer) - keep], self._buffer[len(self._buffer) - keep:]
        if emit:
            pieces.append((emit, reasoning))
        return pieces


class OllamaEngine:
    """Engine adapter for one Ollama server: every `engine: ollama` model."""

    name = "ollama"

    def __init__(self, client: httpx.AsyncClient, url: Callable[[], str],
                 options_for: Callable[[str, str], dict[str, int]] | None = None) -> None:
        self.client = client
        self._url_callback = url
        self._options_for = options_for

    async def _url(self) -> str:
        # The callback reads SQLite; keep it off the event loop.
        return await asyncio.to_thread(self._url_callback)

    async def health(self) -> bool:
        try:
            response = await self.client.get(f"{await self._url()}/api/tags", timeout=5.0)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def load(self, entry: ModelEntry, quant: str) -> None:
        """Ask Ollama to hold the model in memory (keep_alive: -1).

        Embedding models refuse /api/generate and d3 decision models load on the first
        call, so each slot warms up its own way."""
        model = entry.source(quant, "ollama")
        saved = await self._options(entry, "ollama")
        if entry.slot == "embedding":
            path, body = "/api/embed", {"model": model, "input": "", "keep_alive": -1}
        elif entry.slot == "chat":
            body = {"model": model, "prompt": "", "stream": False, "keep_alive": -1}
            if saved:
                body["options"] = dict(saved)  # same options as the chat requests: no reload between them
            path = "/api/generate"
        else:
            path, body = "/api/show", {"model": model}  # only checks the model is installed
        try:
            response = await self.client.post(f"{await self._url()}{path}", json=body, timeout=300.0)
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama failed to load {model}: {error}") from error
        if response.status_code >= 400:
            raise self._status_error(response.status_code, await _error_text(response), model)

    async def _options(self, entry: ModelEntry, engine: str) -> dict[str, int]:
        """Saved per-model options, or {} when none / options_for not configured."""
        if self._options_for is None:
            return {}
        return await asyncio.to_thread(self._options_for, entry.name, engine)

    async def unload(self, entry: ModelEntry, quant: str) -> None:
        """Ask Ollama to free the model now (keep_alive: 0)."""
        model = entry.source(quant, "ollama")
        if entry.slot == "embedding":
            path, body = "/api/embed", {"model": model, "input": "", "keep_alive": 0}
        elif entry.slot == "chat":
            path, body = "/api/generate", {"model": model, "prompt": "", "stream": False, "keep_alive": 0}
        else:
            return  # Ollama frees idle decision models itself
        try:
            response = await self.client.post(f"{await self._url()}{path}", json=body, timeout=30.0)
            if response.status_code == 404:
                return  # already gone
        except httpx.HTTPError:
            return  # unload must never fail a request
        if response.status_code >= 400:
            raise self._status_error(response.status_code, await _error_text(response), model)

    async def downloaded(self) -> set[str]:
        """Names of every model Ollama has on disk.

        `entry.source(quant, "ollama")` may or may not carry `:latest`, so a
        `name:latest` model is listed both with and without the suffix.
        """
        try:
            response = await self.client.get(f"{await self._url()}/api/tags", timeout=15.0)
            response.raise_for_status()
            reply = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise BackendUnavailable(f"Ollama failed to list models: {error}") from error

        names: set[str] = set()
        for model in reply.get("models", []):
            name = model.get("name", "")
            if not name:
                continue
            names.add(name)
            if name.endswith(":latest") and name.count(":") == 1:
                names.add(name.removesuffix(":latest"))
        return names

    async def download(self, entry: ModelEntry, quant: str, progress: Progress) -> None:
        """Pull weights through /api/pull, then rebuild with the build's renderer/parser."""
        model = entry.source(quant, "ollama")
        progress.start(model, None)  # the page adds "Downloading"
        try:
            async with self.client.stream(
                "POST", f"{await self._url()}/api/pull", json={"model": model, "stream": True}, timeout=3600.0,
            ) as response:
                if response.status_code >= 400:
                    raise self._status_error(response.status_code, await _error_text(response), model)
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        piece = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise BackendUnavailable(f"Ollama sent an unreadable pull stream: {error}") from error
                    if not isinstance(piece, dict):
                        continue
                    if piece.get("error"):
                        raise OllamaPullError(str(piece["error"]))
                    if piece.get("total"):
                        progress.set(int(piece.get("completed") or 0), int(piece["total"]))
                    if piece.get("status") == "success":
                        break
                else:
                    raise BackendUnavailable(f"Ollama pull for {model} ended without success")
        except OllamaPullError as error:
            progress.finish()
            raise BackendUnavailable(f"Ollama pull for {model} failed: {error}") from error
        except httpx.HTTPError as error:
            progress.finish()
            raise BackendUnavailable(f"Ollama pull for {model} failed: {error}") from error

        options = entry.options(quant, "ollama")
        if options.get("renderer") or options.get("parser"):
            await self._rebuild(model, options)

        progress.finish()

    async def _rebuild(self, model: str, options: dict[str, str]) -> None:
        """Recreate a pulled model with its own renderer/parser, as its official tag does.

        A Hub import gets generic stop tokens and no renderer, which can end an answer
        after one token. The file is already on disk: no second download.
        """
        layer = await self._model_layer(model)
        if layer is None:
            raise BackendUnavailable(f"Ollama rebuild of {model} found no model layer")
        try:
            response = await self.client.post(
                f"{await self._url()}/api/create",
                json={"model": model, "files": {"model.gguf": layer}, "stream": False, **options},
                timeout=300.0,
            )
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama rebuild of {model} failed: {error}") from error
        if response.status_code >= 400:
            raise self._status_error(response.status_code, await _error_text(response), model)

    async def _model_layer(self, name: str) -> str | None:
        """The `application/vnd.ollama.image.model` layer digest of a registry manifest."""
        host = "registry.ollama.ai"
        if name.startswith(("hf.co/", "huggingface.co/")):
            host, name = name.split("/", 1)
        name, separator, tag = name.partition(":")
        if not separator:
            tag = "latest"
        if host == "registry.ollama.ai" and "/" not in name:
            name = "library/" + name
        url = f"https://{host}/v2/{quote(name, safe='/')}/manifests/{quote(tag, safe='')}"
        try:
            response = await self.client.get(
                url, headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"}, timeout=15.0,
            )
            if response.status_code != 200:
                return None
            manifest = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(manifest, dict) or not isinstance(manifest.get("layers"), list):
            return None
        return next((layer.get("digest") for layer in manifest["layers"]
                     if isinstance(layer, dict) and layer.get("mediaType") == "application/vnd.ollama.image.model"),
                    None)

    async def delete(self, entry: ModelEntry, quant: str) -> None:
        """Remove the model from Ollama's storage; already gone is fine."""
        model = entry.source(quant, "ollama")
        try:
            response = await self.client.request(
                "DELETE", f"{await self._url()}/api/delete", json={"model": model}, timeout=60.0,
            )
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama failed to delete {model}: {error}") from error
        if response.status_code not in (200, 404):
            raise self._status_error(response.status_code, await _error_text(response), model)

    def backend(self, entry: ModelEntry, quant: str) -> Backend:
        return _OllamaBackend(self.client, self._url_callback, entry.source(quant, "ollama"),
                              options_name=entry.name if entry.slot == "chat" else None,
                              options_for=self._options_for)

    def runner(self, entry: ModelEntry, quant: str):
        """Return OllamaRunner for non-chat slots."""
        from .ollama_run import OllamaRunner
        return OllamaRunner(self.client, self._url_callback, entry.source(quant, "ollama"),
                            self._status_error, slot=entry.slot)

    def _status_error(self, status: int, text: str, model: str | None = None) -> RouterError:
        """Same mapping as the connection backend, except 404: the model is missing here,
        so another backend may answer."""
        if status == 404:
            return BackendUnavailable("Ollama does not have this model; download it on the admin page")
        if status in (429, 503):
            return BackendBusy(f"Ollama is busy ({status})")
        if status >= 500:
            return BackendUnavailable(f"Ollama failed with {status}")
        if status in (401, 403):
            # Never echo the body of an auth failure.
            return BackendRejected(status, "Ollama refused the request")
        detail = text[:200] if text else "no detail"
        return BackendRejected(status, f"Ollama refused the request ({status}): {detail}")


class _OllamaBackend:
    """Answers generations through Ollama's /api/chat."""

    def __init__(self, client: httpx.AsyncClient, url: Callable[[], str], model: str,
                 options_name: str | None,
                 options_for: Callable[[str, str], dict[str, int]] | None = None) -> None:
        self.client = client
        self._url_callback = url
        self._model = model
        self.label = "local:ollama"
        self._options_name = options_name
        self._options_for = options_for

    async def _options(self) -> dict[str, int]:
        if self._options_for is None or self._options_name is None:
            return {}
        return await asyncio.to_thread(self._options_for, self._options_name, "ollama")

    def chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        return self._stream(request)

    async def count_tokens(self, request: ChatRequest) -> int | None:
        return None  # no tokenizer over this wire; the dispatcher falls back to the estimate

    async def _stream(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        url = await asyncio.to_thread(self._url_callback)
        body = await self._body(request)
        try:
            async with self.client.stream(
                "POST", f"{url}/api/chat", json=body, timeout=httpx.Timeout(120.0, connect=10.0, read=120.0),
            ) as response:
                if response.status_code >= 400:
                    raise OllamaEngine._status_error(self, response.status_code, await _error_text(response))
                async for event in self._events(response):
                    yield event
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama failed: {error}") from error

    async def _body(self, request: ChatRequest) -> dict[str, Any]:
        saved = await self._options()
        options: dict[str, Any] = {}
        # Saved per-model options go first; request values (temperature, ...) override them.
        for key, value in saved.items():
            options[key] = value
        if request.temperature is not None:
            options["temperature"] = request.temperature
        if request.top_p is not None:
            options["top_p"] = request.top_p
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if request.stop:
            options["stop"] = list(request.stop)

        body: dict[str, Any] = {
            "model": self._model,
            "messages": self._messages(request),
            "stream": True,
            "keep_alive": -1,
            "options": options,
        }
        # tool_choice "none" means no tools at all. Ollama has no other tool_choice:
        # "required" and named tools degrade to plain tool offering.
        if request.tools and request.tool_choice != "none":
            body["tools"] = [
                {"type": "function", "function": {"name": tool.name, "description": tool.description,
                                                  "parameters": tool.parameters}}
                for tool in request.tools
            ]
        return body

    def _messages(self, request: ChatRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        for message in request.messages:
            # Earlier reasoning is not sent back: a model would read it as part of the answer.
            if message.role == "tool":
                messages.extend({"role": "tool", "content": part.content}
                                for part in message.parts if isinstance(part, ToolResultPart))
                continue
            entry: dict[str, Any] = {"role": message.role}
            texts = [part.text for part in message.parts if isinstance(part, TextPart)]
            images = [part.data for part in message.parts if isinstance(part, ImagePart)]
            calls = [part for part in message.parts if isinstance(part, ToolCallPart)]
            for part in message.parts:
                if isinstance(part, ImagePart) and part.url and not part.data:
                    # The router never fetches an image URL, and Ollama needs the bytes.
                    raise Invalid("Ollama needs image data, not an image URL")
            if texts:
                entry["content"] = "\n".join(texts)
            if calls:
                entry["tool_calls"] = [{"function": {"name": call.name, "arguments": _arguments_object(call.arguments)}}
                                       for call in calls]
            if images:
                entry["images"] = images
            if entry != {"role": message.role}:
                messages.append(entry)
        return messages

    async def _events(self, response: httpx.Response) -> AsyncIterator[ChatEvent]:
        finish = "stop"
        usage = Usage()
        done_seen = False
        emitted_calls = 0
        splitter = _ThinkSplitter()

        async for line in response.aiter_lines():
            line = line.strip()
            if not line:
                continue
            try:
                piece = json.loads(line)
            except json.JSONDecodeError as error:
                raise BackendUnavailable(f"Ollama sent an unreadable stream: {error}") from error
            if not isinstance(piece, dict):
                continue
            if piece.get("error"):
                raise BackendUnavailable(f"Ollama error: {piece['error']}")

            message = piece.get("message")
            if not isinstance(message, dict):
                message = {}
            if message.get("thinking"):
                yield ReasoningDelta(message["thinking"])
            for text, reasoning in splitter.feed(message.get("content") or ""):
                yield ReasoningDelta(text) if reasoning else TextDelta(text)
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                if not function.get("name"):
                    continue
                emitted_calls += 1
                yield ToolCall(call.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                               function["name"],
                               _arguments_text(function.get("arguments")))

            if piece.get("done") is True:  # after the message: the last chunk may still carry text
                done_seen = True
                if piece.get("done_reason") == "length":
                    finish = "length"
                if piece.get("eval_count"):
                    usage = Usage(int(piece.get("prompt_eval_count") or 0), int(piece["eval_count"]))
                break

        if not done_seen:
            raise BackendUnavailable("Ollama stream ended without a completion event")
        for text, reasoning in splitter.flush():
            yield ReasoningDelta(text) if reasoning else TextDelta(text)
        if emitted_calls and finish == "stop":
            finish = "tool_calls"
        yield Done(finish, usage)


def _arguments_object(arguments: str) -> dict[str, Any]:
    """ToolCallPart.arguments (JSON text) to the object Ollama expects."""
    if not arguments:
        return {}
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _arguments_text(arguments: Any) -> str:
    """Ollama's tool-call arguments (object or string) to JSON text."""
    if isinstance(arguments, str):
        return arguments
    return json.dumps(arguments or {}, ensure_ascii=False)


async def _error_text(response: httpx.Response) -> str:
    try:
        body = await response.aread()
    except httpx.HTTPError:
        return ""
    try:
        error = json.loads(body).get("error")
        if isinstance(error, str):
            return error
    except (ValueError, AttributeError):
        pass
    return body.decode("utf-8", "replace").strip()
