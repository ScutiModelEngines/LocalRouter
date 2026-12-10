"""Synthesize speech from local Paradee v1.2 weights."""

from __future__ import annotations

import asyncio
import io
import logging
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

if TYPE_CHECKING:
    from paradee import Paradee

_log = logging.getLogger(__name__)


class ParadeeWorker(Worker):
    """One CPU model serving four voices through the shared worker contract."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._model: Paradee | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        def build() -> Paradee:
            from paradee import Paradee

            root = Path(path)
            model_path = root / "onnx" / "paradee_int8.onnx"
            config_path = root / "config.json"
            if not model_path.is_file() or not config_path.is_file():
                raise WorkerError(409, "Paradee weights or config are missing")
            return Paradee(version="1.2", model_path=str(model_path), config_path=str(config_path), threads=1)

        try:
            self._model = await asyncio.to_thread(build)
        except WorkerError:
            raise
        except FileNotFoundError as error:
            raise WorkerError(409, "Paradee weights or config are missing") from error
        except Exception as error:
            _log.exception("Paradee load failed")
            raise WorkerError(503, "Paradee failed to load") from error

    async def unload(self) -> None:
        self._model = None

    async def run(self, request: RunRequest) -> RunResult:
        model = self._model
        if model is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, "unknown Paradee route")

        body = request.json or {}
        text = body.get("input")
        if not isinstance(text, str) or not 1 <= len(text) <= 5000 or not text.strip():
            raise WorkerError(422, "input must contain text and be 1 to 5000 characters")
        voice = body.get("voice")
        if not isinstance(voice, str) or voice not in model.voices:
            raise WorkerError(422, f"voice must be one of {', '.join(model.voices)}")
        speed = body.get("speed", 1.0)
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2:
            raise WorkerError(422, "speed must be a number between 0.5 and 2")
        if body.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        wav = await asyncio.to_thread(self._synthesize, model, text, voice, speed)
        return RunResult(body=wav, media_type="audio/wav")

    @staticmethod
    def _synthesize(model: Paradee, text: str, voice: str, speed: float) -> bytes:
        import numpy as np
        from paradee import SAMPLE_RATE

        audio = model(text, voice=voice, speed=speed)
        if not audio.size:
            raise WorkerError(422, "no speech could be made from that text")
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
        with io.BytesIO() as buffer:
            with wave.open(buffer, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(SAMPLE_RATE)
                wav.writeframes(memoryview(pcm))
            return buffer.getvalue()
