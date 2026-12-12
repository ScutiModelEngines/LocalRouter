"""Recognize one image with the loaded PP-OCRv5 mobile det and rec models on the CPU.

The catalog's paddleocr-vl build has no worker image yet: this worker is CPU-only,
loads the det and rec folders under the build's weights folder and never reaches
the network (every sub-model that would download is switched off, as in the old
OCR_Paddle_Model CPU backend).
"""

from __future__ import annotations

import asyncio
import io
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from worker_common import RunRequest, RunResult, Worker, WorkerError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
# The build's weights folder holds the two model folders the catalog lists.
FOLDER_FILES = {
    "det": ("config.json", "inference.json", "inference.pdiparams", "inference.yml"),
    "rec": ("config.json", "inference.json", "inference.pdiparams", "inference.yml"),
}


def _check_weights(directory: Path) -> None:
    """Check that the det and rec model folders have readable PaddleOCR weights."""
    for folder, names in FOLDER_FILES.items():
        try:
            for name in names:
                with (directory / folder / name).open("rb") as weights:
                    if not weights.read(1):
                        raise WorkerError(503, f"PaddleOCR {folder} weights are empty")
        except FileNotFoundError as exc:
            raise WorkerError(409, f"PaddleOCR {folder} weights are missing") from exc
        except OSError as exc:
            raise WorkerError(503, f"PaddleOCR {folder} weights are unreadable") from exc


def _build_predictor(directory: Path) -> Any:
    """PP-OCRv5 mobile det and rec from local folders on the CPU. Every model that would
    download on its own (orientation, unwarping, line orientation) is switched off, so a
    load from the weights volume never touches the network (the old engine's call)."""
    from paddleocr import PaddleOCR

    return PaddleOCR(
        text_detection_model_name="PP-OCRv5_mobile_det",
        text_detection_model_dir=str(directory / "det"),
        text_recognition_model_name="PP-OCRv5_mobile_rec",
        text_recognition_model_dir=str(directory / "rec"),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        device="cpu",
        enable_mkldnn=False,  # Paddle 3.x oneDNN fails on these models with "ConvertPirAttribute2RuntimeAttribute"
    )


def _validate_image(data: bytes) -> Image.Image:
    """The tesseract checks: one static PNG, JPEG or WebP image under the pixel limit."""
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > MAX_PIXELS:
                raise WorkerError(422, f"The image exceeds {MAX_PIXELS:,} pixels")
            if getattr(image, "n_frames", 1) != 1:
                raise WorkerError(422, "Send one static PNG, JPEG or WebP image")
            image.load()
            return image.copy()
    except WorkerError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise WorkerError(422, "Send a valid PNG, JPEG or WebP image") from exc


def _recognize(predictor: Any, data: bytes) -> tuple[str, float | None]:
    """Validate the image as the tesseract worker does, then run one PP-OCRv5 pass."""
    image = _validate_image(data)
    array = np.ascontiguousarray(np.array(image.convert("RGB"))[:, :, ::-1])  # BGR, the OpenCV convention
    try:
        results = list(predictor.predict(array))
    except WorkerError:
        raise
    except Exception as exc:
        raise WorkerError(502, "PaddleOCR recognition failed") from exc

    lines: list[str] = []
    scores: list[float] = []
    for result in results:
        for text, score in zip(result.get("rec_texts", ()), result.get("rec_scores", ())):
            line = str(text or "").strip()
            if not line:
                continue
            lines.append(line)
            try:
                value = float(score)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                scores.append(min(max(value, 0.0), 1.0))
    # PaddleOCR line scores are 0 to 1; the figure is scaled to the tesseract 0 to 100 one.
    confidence = sum(scores) / len(scores) * 100.0 if scores else None
    return "\n".join(lines), confidence


class PaddleOCRWorker(Worker):
    """One active PP-OCRv5 mobile predictor. Serves the ppocrv5-cpu build only."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._predictor: Any = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        if str(options.get("quant") or "") == "paddleocr-vl":
            raise WorkerError(503, "The paddle worker is CPU-only; the paddleocr-vl build has no worker image yet")
        directory = Path(path)
        await asyncio.to_thread(_check_weights, directory)
        try:
            self._predictor = await asyncio.to_thread(_build_predictor, directory)
        except WorkerError:
            raise
        except Exception as exc:
            raise WorkerError(503, "PaddleOCR failed to load") from exc

    async def unload(self) -> None:
        self._predictor = None

    async def run(self, request: RunRequest) -> RunResult:
        predictor = self._predictor
        if predictor is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/ocr":
            raise WorkerError(422, "PaddleOCR only handles /v1/ocr")
        if len(request.files) != 1 or request.files[0].field != "file":
            raise WorkerError(422, "Send exactly one image part named file")

        data = request.files[0].data
        if len(data) > MAX_UPLOAD_BYTES:
            raise WorkerError(413, "The image exceeds 10 MiB")

        text, confidence = await asyncio.to_thread(_recognize, predictor, data)
        model = self.model or request.model
        body = json.dumps({"text": text, "confidence": confidence, "model": model}, ensure_ascii=False)
        return RunResult(body=body.encode("utf-8"), media_type="application/json")
