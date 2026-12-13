"""KittenTTS 2 text-to-speech on the GPU via the scuti_tts_kitten2 library.

A thin adapter over ``scuti_tts_kitten2.Kitten2`` behind the LocalRouter worker
contract: one GPU build at a time, ``/v1/audio/speech`` synthesis with built-in
voices or zero-shot voice cloning.
"""

from __future__ import annotations

import logging
from typing import Any

from scuti_tts_kitten2 import Kitten2
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)


class Kitten2Worker(Worker):
    """Serve one Kitten2 GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._kitten2: Kitten2 | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = options.get("quant")
        if not isinstance(quant, str):
            raise WorkerError(422, "quant must be one of packed, emb4, full")
        try:
            kitten2 = await Kitten2.load(path, quant)
        except ValueError as exc:
            raise WorkerError(422, "quant must be one of packed, emb4, full") from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, f"weights missing for Kitten2 build {quant!r}") from exc
        except RuntimeError as exc:
            _log.exception("kitten2 load failed")
            raise WorkerError(503, "Kitten2 failed to load") from exc
        self._kitten2 = kitten2

    async def unload(self) -> None:
        if self._kitten2 is not None:
            await self._kitten2.unload()
        self._kitten2 = None

    async def run(self, request: RunRequest) -> RunResult:
        kitten2 = self._kitten2
        if kitten2 is None:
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
        elif not isinstance(voice, str) or voice not in kitten2.voices:
            examples = ", ".join(kitten2.voices[:5])
            raise WorkerError(422, f"voice must be a built-in Kitten2 voice, for example {examples}")

        try:
            wav = await kitten2.synthesize(
                payload.get("input"),
                voice=voice,
                speed=payload.get("speed", 1.0),
                reference=request.files[0].data if request.files else None,
                reference_text=payload.get("reference_text") if request.files else None,
            )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("kitten2 synthesis failed")
            raise WorkerError(
                422, "Kitten2 could not synthesize speech from that input"
            ) from exc
        return RunResult(body=wav, media_type="audio/wav")
