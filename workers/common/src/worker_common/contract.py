"""The worker-side half of the contract: shapes, errors and the Worker base class.

These dataclasses mirror ``localrouter.core.run`` (Task 4A) field for field;
the router builds its copies and the HTTP layer here rebuilds them from the
multipart body. A worker subclass implements :class:`Worker` and never imports
FastAPI — :mod:`worker_common.serve` is the only module that touches the wire.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RunFile:
    """One uploaded file: the multipart part named ``field``."""

    field: str
    filename: str
    media_type: str
    data: bytes


@dataclass(frozen=True)
class RunRequest:
    """A decoded ``/run`` body. ``json``/``form`` come from the ``meta`` part."""

    route: str
    model: str
    json: dict[str, Any] | None = None
    form: dict[str, str] = field(default_factory=dict)
    files: tuple[RunFile, ...] = ()


@dataclass(frozen=True)
class RunResult:
    """The raw response bytes and the Content-Type to answer with."""

    body: bytes
    media_type: str
    status: int = 200


class WorkerError(Exception):
    """A worker refuses a request. The base package turns this into the HTTP
    status named on the exception; the message is the only text the router sees."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Worker:
    """Subclass me: one slot, one model at a time.

    Implement :meth:`load`, :meth:`unload` and :meth:`run`; the base package
    serves them under ``/health``, ``/load``, ``/unload`` and ``/run``. Heavy
    work goes to a thread inside these methods (see ``asyncio.to_thread``) so
    the event loop stays free while the model runs. A blocking call to an
    unload that never returns hangs the run lock forever; keep engines
    closeable.
    """

    slot: str = ""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.model: str | None = None
        self.quant: str | None = None
        self.options: dict[str, Any] = {}

    async def load(self, path: str, options: dict[str, Any]) -> None:
        """Load the weights under ``path`` (relative to the read-only weights
        volume). Raise ``WorkerError(409, ...)`` when files are missing and
        ``WorkerError(503, ...)`` when the load itself fails."""
        raise NotImplementedError

    async def unload(self) -> None:
        """Release the loaded model. Safe to call when nothing is loaded."""
        raise NotImplementedError

    async def run(self, request: RunRequest) -> RunResult:
        """Answer one request. Raise ``WorkerError(422, ...)`` for a bad
        request and ``WorkerError(503, ...)`` when nothing is loaded."""
        raise NotImplementedError
