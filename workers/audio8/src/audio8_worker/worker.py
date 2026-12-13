"""Audio8-TTS-Realistic-Air speech behind the LocalRouter worker contract.

A thin adapter over ``scuti_tts_audio8``: the library loads, warms up and runs
the model, including text splitting. Voice ``none`` for built-in speech, or
zero-shot cloning from one reference clip with its ``reference_text`` (the
pinned revision ships no voice clips).
"""

from __future__ import annotations

import logging
from typing import Any

from scuti_tts_audio8 import Audio8
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)


class Audio8Worker(Worker):
    """Serve one GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._audio8: Audio8 | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = options.get("quant")
        if not isinstance(quant, str):
            raise WorkerError(422, "quant must be one of bfloat16, float32")
        try:
            audio8 = await Audio8.load(path, quant)
        except ValueError as exc:
            raise WorkerError(422, "quant must be one of bfloat16, float32") from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, f"weights missing for the Audio8 build {quant!r}") from exc
        except RuntimeError as exc:
            _log.exception("Audio8 load failed")
            raise WorkerError(503, "Audio8 failed to load") from exc
        self._audio8 = audio8

    async def unload(self) -> None:
        if self._audio8 is not None:
            await self._audio8.unload()
        self._audio8 = None

    async def run(self, request: RunRequest) -> RunResult:
        audio8 = self._audio8
        if audio8 is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        payload = request.json or {}
        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        voice = payload.get("voice")
        if request.files:
            said = payload.get("reference_text")
            if (
                voice is not None
                or len(request.files) != 1
                or not isinstance(said, str)
                or not said.strip()
            ):
                raise WorkerError(
                    422, "voice cloning needs one reference clip, its reference_text and no voice"
                )
        elif not isinstance(voice, str) or voice != "none":
            raise WorkerError(422, 'voice must be "none": Audio8 ships no built-in voice clips')

        try:
            wav = await audio8.synthesize(
                payload.get("input"),
                voice=voice,
                speed=payload.get("speed", 1.0),
                reference=request.files[0].data if request.files else None,
                reference_text=payload.get("reference_text") if request.files else None,
            )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("Audio8 synthesis failed")
            raise WorkerError(422, "Audio8 could not synthesize speech from that input") from exc
        return RunResult(body=wav, media_type="audio/wav")
