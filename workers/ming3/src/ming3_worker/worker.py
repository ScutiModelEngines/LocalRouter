"""Ming3 text-to-speech worker: a thin adapter over the scuti_tts_ming3 library.

``load`` builds a library ``Ming3`` from the weights folder (one build, GPU);
``run`` hands ``input`` and ``voice`` to ``Ming3.synthesize`` and returns its
WAV bytes. Voice and format are validated here; text validation is left to the
library, whose ValueError text reaches the router for the 422 cases.
"""

from __future__ import annotations

import logging
from typing import Any

from scuti_tts_ming3 import VOICES, Ming3
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)


class Ming3Worker(Worker):
    """Serve one GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._ming3: Ming3 | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        try:
            self._ming3 = await Ming3.load(path)
        except FileNotFoundError as exc:
            raise WorkerError(409, "weights missing for Ming3") from exc
        except RuntimeError as exc:
            _log.exception("Ming3 load failed")
            raise WorkerError(503, "Ming3 failed to load") from exc

    async def unload(self) -> None:
        if self._ming3 is not None:
            await self._ming3.unload()
        self._ming3 = None

    async def run(self, request: RunRequest) -> RunResult:
        ming3 = self._ming3
        if ming3 is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        payload = request.json or {}
        voice = payload.get("voice")
        if not isinstance(voice, str) or voice not in VOICES:
            examples = ", ".join(VOICES[:5])
            raise WorkerError(422, f"voice must be a built-in Ming3 voice, for example {examples}")

        speed = payload.get("speed", 1.0)
        if isinstance(speed, bool) or speed != 1.0:
            raise WorkerError(422, "Ming3 supports only speed 1.0")

        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        try:
            wav = await ming3.synthesize(payload.get("input"), voice=voice)
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("Ming3 synthesis failed")
            raise WorkerError(422, "Ming3 could not synthesize speech from that input") from exc

        return RunResult(body=wav, media_type="audio/wav")
