"""Load one Piper voice from local weights and synthesize speech on CPU."""

from __future__ import annotations

import asyncio
import io
import re
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

if TYPE_CHECKING:
    from piper import PiperVoice

VOICE_PATTERN = re.compile(r"([a-z]{2,3})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)")


def _load_voice(model_path: Path) -> PiperVoice:
    from piper import PiperVoice

    config_path = model_path.with_suffix(".onnx.json")
    if not model_path.is_file() or not config_path.is_file():
        raise WorkerError(409, f"weights missing for Piper voice {model_path.stem!r}")
    return PiperVoice.load(model_path, config_path=config_path, use_cuda=False)


def _synthesize(voice: PiperVoice, text: str, speed: float) -> bytes:
    from piper import SynthesisConfig

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(voice.config.sample_rate)
        voice.synthesize_wav(
            text,
            wav,
            syn_config=SynthesisConfig(length_scale=1 / speed),
            set_wav_format=False,
        )
        if not wav.getnframes():
            raise WorkerError(422, "no speech could be made from that text")
    return buffer.getvalue()


class PiperWorker(Worker):
    """Serve one Piper voice at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._loaded: tuple[str, PiperVoice] | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        voice_name = options.get("quant")
        match = VOICE_PATTERN.fullmatch(voice_name) if isinstance(voice_name, str) else None
        if match is None:
            raise WorkerError(422, "quant must be a Piper voice name such as en_US-lessac-medium")
        language, country, speaker, quality = match.groups()
        model_path = Path(path) / language / f"{language}_{country}" / speaker / quality / f"{voice_name}.onnx"
        try:
            voice = await asyncio.to_thread(_load_voice, model_path)
        except WorkerError:
            raise
        except Exception as exc:
            raise WorkerError(503, "piper failed to load") from exc
        self._loaded = (voice_name, voice)

    async def unload(self) -> None:
        self._loaded = None

    async def run(self, request: RunRequest) -> RunResult:
        if self._loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        voice_name, voice = self._loaded
        payload = request.json or {}
        if payload.get("voice") not in ("default", voice_name):
            raise WorkerError(422, f"voice must be 'default' or the loaded voice {voice_name!r}")
        text = payload.get("input")
        if not isinstance(text, str) or len(text) > 5000 or not text.strip():
            raise WorkerError(422, "input must be a non-blank string with 1 to 5000 characters")
        speed = payload.get("speed", 1.0)
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2:
            raise WorkerError(422, "speed must be a number between 0.5 and 2")
        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        audio = await asyncio.to_thread(_synthesize, voice, text, speed)
        return RunResult(body=audio, media_type="audio/wav")
