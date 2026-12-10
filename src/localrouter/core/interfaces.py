"""Structural contracts for model engines and chat backends."""

from collections.abc import AsyncIterator
from typing import Protocol

from ..progress import Progress
from .records import ModelEntry
from .types import ChatEvent, ChatRequest


class Backend(Protocol):
    label: str

    def chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]: ...

    async def count_tokens(self, request: ChatRequest) -> int | None: ...


class EngineAdapter(Protocol):
    name: str

    async def health(self) -> bool: ...

    async def load(self, entry: ModelEntry, quant: str) -> None: ...

    async def unload(self, entry: ModelEntry, quant: str) -> None: ...

    async def downloaded(self) -> set[str]: ...

    async def download(self, entry: ModelEntry, quant: str, progress: Progress) -> None: ...

    async def delete(self, entry: ModelEntry, quant: str) -> None: ...

    def backend(self, entry: ModelEntry, quant: str) -> Backend: ...
