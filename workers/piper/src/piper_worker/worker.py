"""LocalRouter's piper worker: a thin adapter over the scuti_tts_piper library.

``load`` builds a library ``Piper`` from the weights folder (one voice, CPU);
``run`` hands the request fields to ``Piper.synthesize`` and returns its WAV
bytes. The library validates the text and guards inference; its exception
text reaches the router only when the library rejected the request (the 422
cases).
"""

from __future__ import annotations

import logging
from typing import Any

from scuti_tts_piper import Piper
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

QUANT_MESSAGE = "quant must be a Piper voice name such as en_US-lessac-medium"


class PiperWorker(Worker):
    """One scuti_tts_piper voice, CPU only, one synthesis at a time (the
    library guards inference)."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._piper: Piper | None = None
        self._voice_name: str | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        voice_name = options.get("quant")
        if not isinstance(voice_name, str):
            raise WorkerError(422, QUANT_MESSAGE)
        try:
            piper = await Piper.load(path, voice_name)
        except ValueError as exc:
            raise WorkerError(422, QUANT_MESSAGE) from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, f"weights missing for Piper voice {voice_name!r}") from exc
        except RuntimeError as exc:
            _log.exception("piper load failed")
            raise WorkerError(503, "piper failed to load") from exc
        self._piper = piper
        self._voice_name = voice_name

    async def unload(self) -> None:
        self._piper = None
        self._voice_name = None

    async def run(self, request: RunRequest) -> RunResult:
        piper = self._piper
        if piper is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        voice_name = self._voice_name
        payload = request.json or {}
        if payload.get("voice") not in ("default", voice_name):
            raise WorkerError(422, f"voice must be 'default' or the loaded voice {voice_name!r}")
        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        try:
            wav = await piper.synthesize(
                payload.get("input"),
                voice=payload["voice"],
                speed=payload.get("speed", 1.0),
            )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("synthesis failed")
            raise WorkerError(502, "piper could not synthesize speech") from exc

        return RunResult(body=wav, media_type="audio/wav")
