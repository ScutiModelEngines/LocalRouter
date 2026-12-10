"""English transcription using local Moonshine ONNX weights on CPU."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np

from worker_common import RunRequest, RunResult, Worker, WorkerError
from worker_common.audio import SAMPLE_RATE, decode_audio

FORMATS = ("json", "text", "verbose_json")
CHUNK_SAMPLES = 30 * SAMPLE_RATE
SEARCH_SAMPLES = 4 * SAMPLE_RATE
WINDOW_SAMPLES = SAMPLE_RATE // 10
MIN_SAMPLES = WINDOW_SAMPLES


class MoonshineWorker(Worker):
    """Serve one English Moonshine model through the transcription worker contract."""

    slot = "transcription"

    def __init__(self) -> None:
        super().__init__()
        self._model: tuple[Any, Any] | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        size, _, precision = str(options.get("quant") or Path(path).name).partition("-")
        if size not in ("tiny", "base") or precision not in ("float", "quantized"):
            raise WorkerError(422, "expected a tiny or base build with float or quantized precision")

        def build() -> tuple[Any, Any]:
            from moonshine_onnx import MoonshineOnnxModel, load_tokenizer

            folder = Path(path) / "onnx" / "merged" / size / precision
            if not all((folder / name).is_file() for name in ("encoder_model.onnx", "decoder_model_merged.onnx")):
                raise WorkerError(409, "Moonshine weights are missing")
            return MoonshineOnnxModel(models_dir=str(folder), model_name=f"moonshine/{size}"), load_tokenizer()

        try:
            self._model = await asyncio.to_thread(build)
        except WorkerError:
            raise
        except Exception as exc:
            raise WorkerError(503, "Moonshine failed to load") from exc

    async def unload(self) -> None:
        self._model = None

    async def run(self, request: RunRequest) -> RunResult:
        loaded = self._model
        if loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/transcriptions":
            raise WorkerError(422, f"unknown route {request.route!r}")
        file = next((file for file in request.files if file.field == "file"), None)
        if file is None:
            raise WorkerError(422, "multipart needs a file part named file")

        response_format = request.form.get("response_format", "json")
        if response_format not in FORMATS:
            raise WorkerError(422, f"response_format must be one of {', '.join(FORMATS)}")
        if request.form.get("language", "auto") not in ("", "auto", "en"):
            raise WorkerError(422, "Moonshine only supports English")

        return await asyncio.to_thread(self._transcribe, file.data, loaded, response_format)

    @staticmethod
    def _transcribe(data: bytes, loaded: tuple[Any, Any], response_format: str) -> RunResult:
        audio = decode_audio(data)
        model, tokenizer = loaded
        segments = []
        start = 0
        while start < len(audio):
            end = min(start + CHUNK_SAMPLES, len(audio))
            if end < len(audio):
                # Cut long clips at a quiet 100 ms window near the chunk boundary.
                windows = audio[end - SEARCH_SAMPLES:end].reshape(-1, WINDOW_SAMPLES)
                quietest = int(np.abs(windows).mean(axis=1).argmin())
                end = end - SEARCH_SAMPLES + quietest * WINDOW_SAMPLES + WINDOW_SAMPLES // 2
            piece = audio[start:end]
            if len(piece) < MIN_SAMPLES:
                piece = np.pad(piece, (0, MIN_SAMPLES - len(piece)))
            max_tokens = max(8, (end - start) * 6 // SAMPLE_RATE)
            tokens = model.generate(piece[None], max_len=max_tokens)
            text = tokenizer.decode_batch(tokens)[0].strip()
            if text:
                segments.append({
                    "id": len(segments),
                    "start": round(start / SAMPLE_RATE, 2),
                    "end": round(end / SAMPLE_RATE, 2),
                    "text": text,
                    "words": [],
                })
            start = end

        text = " ".join(segment["text"] for segment in segments)
        if response_format == "text":
            return RunResult(text.encode("utf-8"), "text/plain; charset=utf-8")
        payload: dict[str, Any] = {
            "text": text,
            "language": "en",
            "duration": round(len(audio) / SAMPLE_RATE, 2),
        }
        if response_format == "verbose_json":
            payload["segments"] = segments
        return RunResult(json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")
