"""LocalRouter's paradee worker: a thin adapter over the scuti_tts_paradee library.

``load`` builds a library ``Paradee`` from the weights folder (int8, CPU);
``run`` hands the JSON body to ``Paradee.synthesize`` and returns the WAV
bytes. The library validates text, voice and speed and guards inference;
its exception text reaches the router only when the library rejected the
request (the 422 cases).
"""

from __future__ import annotations

import logging
from typing import Any

from scuti_tts_paradee import Paradee
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)


class ParadeeWorker(Worker):
    """One scuti_tts_paradee model, CPU only, one synthesis at a time
    (the library guards inference)."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._paradee: Paradee | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        try:
            self._paradee = await Paradee.load(path)
        except FileNotFoundError as exc:
            raise WorkerError(409, "Paradee weights or config are missing") from exc
        except RuntimeError as exc:
            _log.exception("Paradee load failed")
            raise WorkerError(503, "Paradee failed to load") from exc

    async def unload(self) -> None:
        self._paradee = None

    async def run(self, request: RunRequest) -> RunResult:
        model = self._paradee
        if model is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, "unknown Paradee route")
        body = request.json or {}
        voice = body.get("voice")
        if not isinstance(voice, str) or voice not in model.voices:
            raise WorkerError(422, f"voice must be one of {', '.join(model.voices)}")
        if body.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        try:
            wav = await model.synthesize(
                body.get("input"),
                voice=voice,
                speed=body.get("speed", 1.0),
            )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("Paradee synthesis failed")
            raise WorkerError(502, "Paradee could not synthesize speech") from exc

        return RunResult(body=wav, media_type="audio/wav")
