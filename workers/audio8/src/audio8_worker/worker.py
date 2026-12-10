"""Load local Audio8-TTS-Realistic-Air weights and speak on the GPU.

The model is remote code from the Hub (`trust_remote_code`), so the catalog pins
one revision and the worker never talks to the network: everything loads from
the weights volume. Built-in voices only — and the pinned revision ships no
voice clips at all, so the only voice is ``none`` (no reference clip: the model
picks a voice itself, like the old service without a voice). Reference clips
and cloning stay with the old TTS_Audio8_Model service; this worker takes none.

Text over 150 characters is split before the model sees it (upstream: longer
input lowers quality), same as the old service. One generation runs at a time
(the shared worker lock holds one request at a time anyway).
"""

from __future__ import annotations

import asyncio
import io
import re
import wave
from pathlib import Path
from typing import Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

MODEL_ID = "Edge0/Audio8-TTS-Realistic-Air"
REVISION = "23c305cc013fde378edb459f538317043c993a74"
DTYPES = {
    "bfloat16": "bfloat16",
    "float32": "float32",
}
MAX_CHARS = 150  # upstream: keep each piece within 150 characters
MAX_NEW_TOKENS = 1024  # the old service's default per piece; retried once with RETRY_TOKENS
RETRY_TOKENS = 2000
TEMPERATURE = 0.8  # the old service's default
BOUNDARY = re.compile(r"(?<=[.!?;:])\s+|(?<=[。！？；：])\s*")  # not inside "3.14" or "10:30"
REQUIRED_FILES = ("config.json", "model.safetensors", "codec.pth", "tokenizer.json", "processing_arktts.py")


def _split_text(text: str) -> list[str]:
    """Sentences of at most MAX_CHARS characters, packed; a longer sentence is cut
    at spaces, or hard when it has none (Chinese, Japanese). Same shape as the
    old service's Engine.split_text."""
    pieces: list[str] = []
    current = ""
    for sentence in filter(None, (part.strip() for part in BOUNDARY.split(text.strip()))):
        while len(sentence) > MAX_CHARS:
            cut = sentence.rfind(" ", 0, MAX_CHARS + 1)
            cut = cut if cut > 0 else MAX_CHARS
            sentence, rest = sentence[:cut].strip(), sentence[cut:].strip()
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence)
            sentence = rest
        if len(current) + len(sentence) + 1 <= MAX_CHARS:
            current = f"{current} {sentence}".strip()
        else:
            if current:
                pieces.append(current)
            current = sentence
    if current:
        pieces.append(current)
    return [piece for piece in pieces if any(char.isalnum() for char in piece)]  # "..." has nothing to say


def _load_model(path: Path, dtype_name: str) -> tuple[Any, Any, int]:
    """Blocking: run in a thread. Returns (model, processor, sample rate)."""
    if not all((path / name).is_file() for name in REQUIRED_FILES):
        raise WorkerError(409, f"weights missing for the Audio8 build {dtype_name!r}")

    import torch

    if not torch.cuda.is_available():
        raise WorkerError(503, "Audio8 needs an NVIDIA GPU")

    # trust_remote_code is required: the model ships no pip package. The revision
    # is the pinned commit and the files come from the read-only weights volume,
    # so nothing here reaches the network.
    from transformers import AutoModel, AutoProcessor

    processor = AutoProcessor.from_pretrained(
        str(path), revision=REVISION, local_files_only=True, trust_remote_code=True
    )
    model = AutoModel.from_pretrained(
        str(path),
        revision=REVISION,
        local_files_only=True,
        trust_remote_code=True,
        dtype=getattr(torch, dtype_name),
    ).eval().to("cuda")
    return model, processor, int(model.config.codec_sample_rate)


def _speak_piece(model: Any, processor: Any, text: str, max_new_tokens: int = MAX_NEW_TOKENS) -> bytes:
    """One piece of text as 16-bit little-endian mono PCM at the codec rate."""
    import torch

    with torch.no_grad():
        inputs = {name: value.to("cuda") for name, value in processor(text, return_tensors="pt").items()}
        for limit in dict.fromkeys((max_new_tokens, max(max_new_tokens, RETRY_TOKENS))):
            out = model.generate(
                **inputs, max_new_tokens=limit, temperature=TEMPERATURE, top_p=0.95, top_k=50,
                do_sample=True, return_dict_in_generate=True,
            )
            if bool(out.finished[0]):
                break
        waves, lengths = model.decode_audio(out.codes)
        piece = waves[0, : int(lengths[0])].float().clamp(-1.0, 1.0)
        return (piece * 32767).to(torch.int16).cpu().numpy().astype("<i2").tobytes()


class Audio8Worker(Worker):
    """Serve one GPU build at a time using the shared worker lock."""

    slot = "speech"

    def __init__(self) -> None:
        super().__init__()
        self._loaded: tuple[Any, Any, int] | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        dtype_name = options.get("quant")
        if not isinstance(dtype_name, str) or dtype_name not in DTYPES:
            raise WorkerError(422, f"quant must be one of {', '.join(DTYPES)}")
        try:
            loaded = await asyncio.to_thread(_load_model, Path(path), DTYPES[dtype_name])
        except WorkerError:
            raise
        except FileNotFoundError as exc:
            raise WorkerError(409, f"weights missing for the Audio8 build {dtype_name!r}") from exc
        except Exception as exc:
            raise WorkerError(503, "Audio8 failed to load") from exc

        model, processor, _ = loaded

        def warm() -> None:
            # The first call costs seconds of GPU setup; pay it at load, not on a request.
            try:
                _speak_piece(model, processor, "Warm up.", max_new_tokens=64)
            except Exception as exc:
                raise WorkerError(503, "Audio8 failed to load") from exc

        await asyncio.to_thread(warm)
        self._loaded = loaded

    async def unload(self) -> None:
        self._loaded = None

    async def run(self, request: RunRequest) -> RunResult:
        if self._loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/speech":
            raise WorkerError(422, f"unknown route {request.route!r}")

        payload = request.json or {}
        voice = payload.get("voice")
        if not isinstance(voice, str) or voice != "none":
            raise WorkerError(422, 'voice must be "none": Audio8 ships no built-in voice clips and takes no reference clips')
        text = payload.get("input")
        if not isinstance(text, str) or len(text) > 5000 or not text.strip():
            raise WorkerError(422, "input must be a non-blank string with 1 to 5000 characters")
        speed = payload.get("speed", 1.0)
        if isinstance(speed, bool) or speed != 1.0:
            raise WorkerError(422, "Audio8 supports only speed 1.0")
        if payload.get("response_format", "wav") != "wav":
            raise WorkerError(422, "only wav is supported")
        if not _split_text(text):
            raise WorkerError(422, "no speech could be made from that input")

        audio = await asyncio.to_thread(self._synthesize, text)
        return RunResult(body=audio, media_type="audio/wav")

    def _synthesize(self, text: str) -> bytes:
        """All pieces of one call joined into one 16-bit mono WAV at the codec rate."""
        loaded = self._loaded
        if loaded is None:
            raise WorkerError(503, "nothing loaded")
        model, processor, rate = loaded
        parts: list[bytes] = []
        try:
            for piece in _split_text(text):
                parts.append(_speak_piece(model, processor, piece))
        except (ValueError, RuntimeError) as exc:
            raise WorkerError(422, "Audio8 could not synthesize speech from that input") from exc
        pcm = b"".join(parts)
        if not pcm:
            raise WorkerError(422, "no speech could be made from that input")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        return buffer.getvalue()
