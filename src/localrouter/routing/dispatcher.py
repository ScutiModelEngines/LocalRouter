"""Backend dispatch: try a slot's backends in order until one answers."""

import asyncio
from collections.abc import AsyncIterator

import httpx

from ..core.errors import AllBackendsFailed, BackendBusy, BackendUnavailable, Invalid
from ..core.interfaces import Backend
from ..core.records import ModelEntry
from ..core.run import RunRequest, RunResult, Runner
from ..core.types import ChatEvent, ChatRequest, ImagePart, estimate_tokens
from .connection import ConnectionBackend
from .run_connection import ConnectionRunner
from .slots import SlotService

# One attempt cap: a hung backend holds the request at most this long per read.
CHAT_TIMEOUT = httpx.Timeout(120.0, connect=10.0, read=120.0, write=10.0)

# One attempt cap for a non-streamed run.
RUN_TIMEOUT = 120.0


class Dispatcher:
    """Builds the backend list from the slot config, then tries them in order.

    Retry only on retryable errors (BackendUnavailable, BackendBusy). After the first
    event, errors propagate to the caller (the API adapters render them into their shape).
    """

    def __init__(self, slots: SlotService, store, catalog, engines, client: httpx.AsyncClient) -> None:
        self.slots = slots
        self.store = store
        self.catalog = catalog
        self.engines = engines
        self.client = client

    async def chat(self, request: ChatRequest) -> tuple[str, AsyncIterator[ChatEvent]]:
        """Resolve the slot, build backends, try each until one yields its first event.

        Returns `(backend label, events)` where `events` starts with the first event that
        was awaited, so every fallback happens before any response is sent.
        """
        config = await asyncio.to_thread(self.slots.resolve, "chat", request.model)
        backends = await self._backends(config, request)
        if not backends:
            raise AllBackendsFailed("Slot 'chat' has no usable backends")

        failures: list[str] = []
        all_busy = True
        for label, backend in backends:
            iterator = backend.chat(request)
            try:
                first_event = await asyncio.wait_for(iterator.__anext__(), timeout=CHAT_TIMEOUT.read)
            except Invalid:
                raise
            except (TimeoutError, StopAsyncIteration) as error:
                reason = "timed out" if isinstance(error, TimeoutError) else "sent no answer"
                failures.append(f"{label}: {BackendUnavailable(reason).message}")
                all_busy = False
                continue
            except Exception as error:  # noqa: BLE001 - decide retry vs propagate per error type
                if not self._retryable(error):
                    raise
                failures.append(f"{label}: {getattr(error, 'message', str(error))}")
                all_busy = all_busy and self._is_busy(error)
                continue

            async def stream(first=first_event, source=iterator) -> AsyncIterator[ChatEvent]:
                try:
                    yield first
                    async for event in source:
                        yield event
                finally:
                    await source.aclose()  # a caller that stops reading must stop the generation

            return label, stream()

        message = ("All backends failed. " + "; ".join(failures)) if failures else "All backends failed."
        raise AllBackendsFailed(message, all_busy=all_busy)

    async def run(self, slot: str, request: RunRequest) -> tuple[str, RunResult]:
        """Non-chat slots: resolve the slot, build runners, try each until one answers.

        Same rules as `chat`: retry only retryable errors, a backend 4xx (BackendRejected)
        propagates to the caller, all failures give AllBackendsFailed. Runners are not
        streamed, so the whole attempt is capped by the read timeout.
        """
        config = await asyncio.to_thread(self.slots.resolve, slot, request.model)
        runners = await self._runners(config, slot)
        if not runners:
            raise AllBackendsFailed(f"Slot {slot!r} has no usable backends")

        failures: list[str] = []
        all_busy = True
        for label, runner in runners:
            try:
                result = await asyncio.wait_for(runner.run(request), timeout=RUN_TIMEOUT)
            except Invalid:
                raise
            except TimeoutError:
                failures.append(f"{label}: {BackendUnavailable('timed out').message}")
                all_busy = False
                continue
            except Exception as error:  # noqa: BLE001 - decide retry vs propagate per error type
                if not self._retryable(error):
                    raise
                failures.append(f"{label}: {getattr(error, 'message', str(error))}")
                all_busy = all_busy and self._is_busy(error)
                continue
            return label, result

        message = (f"All backends failed. " + "; ".join(failures)) if failures else "All backends failed."
        raise AllBackendsFailed(message, all_busy=all_busy)

    async def count_tokens(self, request: ChatRequest) -> int:
        config = await asyncio.to_thread(self.slots.resolve, "chat", request.model)
        backends = await self._backends(config, request, check_capabilities=False)
        if backends:
            answer = await backends[0][1].count_tokens(request)
            if answer is not None:
                return answer
        return estimate_tokens(request)

    # ------------------------------------------------------------------ backend building

    async def _backends(self, config, request: ChatRequest,
                        check_capabilities: bool = True) -> list[tuple[str, Backend]]:
        """Build each backend ref in order. Local backends get capability checks here."""
        built: list[tuple[str, Backend]] = []
        for ref in config.backends:
            if ref.kind == "local":
                entry = self.catalog.get(config.model)
                if entry is None:
                    continue
                quant = config.quant or ""
                engine_name = config.engine or ""
                engine = self.engines.get(engine_name)
                if engine is None:
                    continue
                if check_capabilities:
                    self._check_capabilities(entry, request)
                built.append((f"local:{engine_name}", engine.backend(entry, quant)))
            elif ref.kind == "connection":
                connection = await asyncio.to_thread(self.store.connection, ref.connection_id)
                if connection is None:
                    continue
                remote = ref.remote_model or config.model or ""
                built.append((f"connection:{connection.name}",
                              ConnectionBackend(self.client, connection, remote)))
        return built

    async def _runners(self, config, slot: str) -> list[tuple[str, Runner]]:
        """Build each backend ref in order into a runner. An engine without `runner`
        cannot serve the slot, per the plan."""
        built: list[tuple[str, Runner]] = []
        for ref in config.backends:
            if ref.kind == "local":
                entry = self.catalog.get(config.model)
                if entry is None:
                    continue
                quant = config.quant or ""
                engine_name = config.engine or ""
                engine = self.engines.get(engine_name)
                if engine is None:
                    continue
                make_runner = getattr(engine, "runner", None)
                if make_runner is None:
                    raise Invalid(f"Engine {engine_name!r} cannot serve slot {slot!r}")
                built.append((f"local:{engine_name}", make_runner(entry, quant)))
            elif ref.kind == "connection":
                connection = await asyncio.to_thread(self.store.connection, ref.connection_id)
                if connection is None:
                    continue
                remote = ref.remote_model or config.model or ""
                built.append((f"connection:{connection.name}",
                              ConnectionRunner(self.client, connection, remote)))
        return built

    def _check_capabilities(self, entry: ModelEntry, request: ChatRequest) -> None:
        tools_wanted = bool(request.tools)
        images_wanted = any(isinstance(part, ImagePart) for message in request.messages for part in message.parts)
        if tools_wanted and "tools" not in entry.capabilities:
            raise Invalid(f"Model {entry.name!r} does not support tools")
        if images_wanted and "vision" not in entry.capabilities:
            raise Invalid(f"Model {entry.name!r} does not support images")

    # ------------------------------------------------------------------ per-backend attempt

    def _retryable(self, error: BaseException) -> bool:
        return getattr(error, "retryable", False)

    def _is_busy(self, error: BaseException) -> bool:
        return isinstance(error, BackendBusy)
