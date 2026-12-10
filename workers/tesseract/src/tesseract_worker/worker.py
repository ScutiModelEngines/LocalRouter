"""Recognize one image using the active Tesseract build."""

from __future__ import annotations

import asyncio
import io
import json
import math
import shlex
import shutil
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image
from worker_common import RunRequest, RunResult, Worker, WorkerError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
TIMEOUT_SECONDS = 110


def _summarize_words(data: dict[str, list[Any]]) -> tuple[str, float | None]:
    """Preserve line breaks and average valid, nonempty word confidences."""
    lines: list[str] = []
    words: list[str] = []
    previous_line = None
    score_total = 0.0
    word_count = 0
    for index, value in enumerate(data["text"]):
        word = value.strip()
        if data["level"][index] != 5 or not word:
            continue
        score = float(data["conf"][index])
        if not math.isfinite(score) or not 0 <= score <= 100:
            continue
        line = tuple(data[key][index] for key in ("page_num", "block_num", "par_num", "line_num"))
        if previous_line is not None and line != previous_line:
            lines.append(" ".join(words))
            words = []
        words.append(word)
        previous_line = line
        score_total += score
        word_count += 1
    if words:
        lines.append(" ".join(words))
    return "\n".join(lines), score_total / word_count if word_count else None


def _recognize(data: bytes, directory: Path) -> tuple[str, float | None]:
    """Decode one static image and run Tesseract against the selected tessdata directory."""
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > MAX_PIXELS:
                raise WorkerError(422, f"The image exceeds {MAX_PIXELS:,} pixels")
            if getattr(image, "n_frames", 1) != 1:
                raise WorkerError(422, "Send one static PNG, JPEG or WebP image")
            image.load()
            try:
                words = pytesseract.image_to_data(
                    image,
                    lang="eng",
                    config=f"--oem 1 --tessdata-dir {shlex.quote(str(directory))}",
                    output_type=pytesseract.Output.DICT,
                    timeout=TIMEOUT_SECONDS,
                )
            except (OSError, RuntimeError) as exc:
                raise WorkerError(502, "Tesseract recognition failed or timed out") from exc
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise WorkerError(422, "Send a valid PNG, JPEG or WebP image") from exc

    return _summarize_words(words)


def _check_weights(directory: Path) -> None:
    """Check that the selected build has readable English weights."""
    try:
        with (directory / "eng.traineddata").open("rb") as weights:
            if not weights.read(1):
                raise WorkerError(503, "Tesseract weights are empty")
    except FileNotFoundError as exc:
        raise WorkerError(409, "Tesseract English weights are missing") from exc
    except OSError as exc:
        raise WorkerError(503, "Tesseract weights are unreadable") from exc
    if shutil.which("tesseract") is None:
        raise WorkerError(503, "Tesseract executable is missing")


class TesseractWorker(Worker):
    """One active tessdata directory. Each run starts its own Tesseract process."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._directory: Path | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        directory = Path(path)
        await asyncio.to_thread(_check_weights, directory)
        self._directory = directory

    async def unload(self) -> None:
        self._directory = None

    async def run(self, request: RunRequest) -> RunResult:
        directory = self._directory
        if directory is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/ocr":
            raise WorkerError(422, "Tesseract only handles /v1/ocr")
        if len(request.files) != 1 or request.files[0].field != "file":
            raise WorkerError(422, "Send exactly one image part named file")

        data = request.files[0].data
        if len(data) > MAX_UPLOAD_BYTES:
            raise WorkerError(413, "The image exceeds 10 MiB")

        text, confidence = await asyncio.to_thread(_recognize, data, directory)
        model = self.model or request.model
        body = json.dumps({"text": text, "confidence": confidence, "model": model}, ensure_ascii=False)
        return RunResult(body=body.encode("utf-8"), media_type="application/json")
