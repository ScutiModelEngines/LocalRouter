"""Load local Ming3 weights and synthesize built-in voices on the GPU.

Ming3 is a dense 0.5B TTS model from inclusionAI. Uses the upstream MingTTS class
from the old TTS_Ming3_Model service, vendored in src/_upstream.

Built-in voices (hardcoded, matching the old service):
- US_Emma
- UK_George
- UK_Charlotte
- 灵小柔
- 灵楷
"""

from __future__ import annotations

import asyncio
import io
import sys
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

# Make _upstream importable - it uses flat (non-relative) imports
_upstream_path = Path(__file__).parent.parent / "_upstream"
if str(_upstream_path) not in sys.path:
    sys.path.insert(0, str(_upstream_path))

if TYPE_CHECKING:
    from ming_tts import MingTTS

# Built-in voices as defined in the old service's engine.py
BUILTIN_VOICES = ("US_Emma", "UK_George", "UK_Charlotte", "灵小柔", "灵楷")

# Required weight files from the old service (model snapshot)
WEIGHT_FILES = ("config.json", "model.safetensors", "campplus.onnx", "tokenizer.json")


def _load_model(path: Path) -> Any:
    """Load Ming3 model from path. Raises WorkerError on failure."""
    import torch

    if not torch.cuda.is_available():
        raise WorkerError(503, "Ming3 needs an NVIDIA GPU")

    from ming_tts import MingTTS

    # Check required files exist
    if not all((path / name).is_file() for name in WEIGHT_FILES):
        missing = [name for name in WEIGHT_FILES if not (path / name).is_file()]
        raise WorkerError(409, f"weights missing: {', '.join(missing)}")

    model = MingTTS(str(path), device="cuda", text_normalization=False, cache_prompts=False)
    return model


def _synthesize(model: Any, text: str, voice: str) -> bytes:
    """Generate WAV audio from text using the model."""
    import numpy as np
    import torch

    # Prepare text for the model
    text = text.strip()
    if not text:
        raise WorkerError(422, "input must not be empty")

    # Use the IP (identity prompt) mode with the voice as the speaker control
    # This is how built-in voices are selected in the old service (task="IP", controls={"ip": voice})
    with torch.inference_mode():
        waveform = model.synthesize(
            task="IP",
            text=text,
            controls={"ip": voice},
            temperature=0.0,
            max_decode_steps=1000,
            trim_silence=True,
            raw_text=False,
        )

    if waveform is None or waveform.numel() == 0:
        raise WorkerError(422, "no speech could be made from that input")

    # Convert to 16-bit mono WAV
    waveform = waveform.detach().cpu().float()
    if waveform.ndim > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    pcm = (np.clip(waveform.numpy().reshape(-1), -1, 1) * 32767).astype("<i2")

    # Get sample rate from model
    sample_rate = int(model.sample_rate)

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        wav.writeframes(pcm.tobytes())

    return buffer.getvalue()


class Ming3Worker(Worker):
    """Serve one GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._loaded: Any = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        try:
            self._loaded = await asyncio.to_thread(_load_model, Path(path))
        except WorkerError:
            raise
        except FileNotFoundError as exc:
            raise WorkerError(409, "weights missing for Ming3") from exc
        except Exception as exc:
            raise WorkerError(503, "Ming3 failed to load") from exc

    async def unload(self) -> None:
        self._loaded = None

    async def run(self, request: RunRequest) -> RunResult:
        if self._loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        model = self._loaded
        payload = request.json or {}
        voice = payload.get("voice")
        if not isinstance(voice, str) or voice not in BUILTIN_VOICES:
            examples = ", ".join(BUILTIN_VOICES[:5])
            raise WorkerError(422, f"voice must be a built-in Ming3 voice, for example {examples}")

        text = payload.get("input")
        if not isinstance(text, str) or len(text) > 5000 or not text.strip():
            raise WorkerError(422, "input must be a non-blank string with 1 to 5000 characters")

        speed = payload.get("speed", 1.0)
        if isinstance(speed, bool) or speed != 1.0:
            raise WorkerError(422, "Ming3 supports only speed 1.0")

        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")

        audio = await asyncio.to_thread(_synthesize, model, text, voice)
        return RunResult(body=audio, media_type="audio/wav")