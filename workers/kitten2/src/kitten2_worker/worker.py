"""Load local KittenTTS 2 weights and synthesize built-in voices on the GPU."""

from __future__ import annotations

import asyncio
import io
import tempfile
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

if TYPE_CHECKING:
    from kittenml.kittentts2 import KittenTTS2

WEIGHT_FILES = {
    "packed": "lm/model-ternary.safetensors",
    "emb4": "lm/model-tl2-emb4.safetensors",
    "full": "lm/model.safetensors",
}


def _load_model(path: Path, quant: str) -> tuple[KittenTTS2, tuple[str, ...]]:
    required = ("config.json", "voices/voices.json", WEIGHT_FILES[quant])
    if not all((path / name).is_file() for name in required):
        raise WorkerError(409, f"weights missing for Kitten2 build {quant!r}")

    import torch

    if not torch.cuda.is_available():
        raise WorkerError(503, "Kitten2 needs an NVIDIA GPU")

    from kittenml import KittenTTS

    model = KittenTTS(str(path), device="cuda", weights=quant, decoder="default")
    voices = tuple(sorted(model.available_voices))
    if not voices:
        raise WorkerError(503, "Kitten2 loaded without built-in voices")
    return model, voices


def _synthesize(model: KittenTTS2, text: str, voice: str | None, clip: tuple[bytes, str] | None = None) -> bytes:
    import numpy as np

    try:
        if clip is None:
            samples = model.generate(text, voice=voice)
        else:
            # The model reads the reference from a file; it lives only for this call. The transcript is given,
            # so the model never loads Whisper.
            with tempfile.TemporaryDirectory(prefix="kitten2-ref-") as folder:
                reference = Path(folder) / "reference.wav"
                reference.write_bytes(clip[0])
                samples = model.generate(text, reference=str(reference), reference_text=clip[1])
    except (ValueError, RuntimeError) as exc:
        raise WorkerError(422, "Kitten2 could not synthesize speech from that input") from exc
    if samples.size == 0:
        raise WorkerError(422, "no speech could be made from that input")

    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, int(model.sample_rate), 0, "NONE", "not compressed"))
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


class Kitten2Worker(Worker):
    """Serve one GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._loaded: tuple[KittenTTS2, tuple[str, ...]] | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = options.get("quant")
        if not isinstance(quant, str) or quant not in WEIGHT_FILES:
            raise WorkerError(422, f"quant must be one of {', '.join(WEIGHT_FILES)}")
        try:
            self._loaded = await asyncio.to_thread(_load_model, Path(path), quant)
        except WorkerError:
            raise
        except FileNotFoundError as exc:
            raise WorkerError(409, f"weights missing for Kitten2 build {quant!r}") from exc
        except Exception as exc:
            raise WorkerError(503, "Kitten2 failed to load") from exc

    async def unload(self) -> None:
        self._loaded = None

    async def run(self, request: RunRequest) -> RunResult:
        if self._loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        model, voices = self._loaded
        payload = request.json or {}
        voice = payload.get("voice")
        clip = None
        if request.files:
            said = payload.get("reference_text")
            if voice is not None or len(request.files) != 1 or not isinstance(said, str) or not said.strip():
                raise WorkerError(422, "voice cloning needs one reference clip, its reference_text and no voice")
            clip = (request.files[0].data, said)
        elif not isinstance(voice, str) or voice not in voices:
            examples = ", ".join(voices[:5])
            raise WorkerError(422, f"voice must be a built-in Kitten2 voice, for example {examples}")
        text = payload.get("input")
        if not isinstance(text, str) or len(text) > 5000 or not text.strip():
            raise WorkerError(422, "input must be a non-blank string with 1 to 5000 characters")
        speed = payload.get("speed", 1.0)
        if isinstance(speed, bool) or speed != 1.0:
            raise WorkerError(422, "Kitten2 supports only speed 1.0")
        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        audio = await asyncio.to_thread(_synthesize, model, text, voice, clip)
        return RunResult(body=audio, media_type="audio/wav")
