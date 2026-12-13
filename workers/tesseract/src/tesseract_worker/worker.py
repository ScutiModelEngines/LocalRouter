"""LocalRouter's tesseract worker: a thin adapter over the scuti_ocr_tesseract library.

``load`` builds a library ``Tesseract`` from the weights folder (one build,
CPU; each call starts its own Tesseract process); ``run`` hands the uploaded
image to ``Tesseract.recognize`` and returns its text and confidence as JSON.
The library validates the image and guards recognition; its exception text
reaches the router only when the library rejected the request (the 422
cases).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from scuti_ocr_tesseract import Tesseract
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class TesseractWorker(Worker):
    """One scuti_ocr_tesseract build, CPU only, one recognition at a time
    (the library runs its own Tesseract process per call)."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._tesseract: Tesseract | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        # The weights path already ends with the build name, e.g. .../tesseract/fast.
        folder, build = Path(path).parent, Path(path).name
        try:
            tesseract = await Tesseract.load(folder, build)
        except ValueError as exc:
            raise WorkerError(422, "quant must be fast or accurate") from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, "Tesseract English weights are missing") from exc
        except RuntimeError as exc:
            _log.exception("tesseract load failed")
            raise WorkerError(503, "Tesseract failed to load") from exc
        self._tesseract = tesseract

    async def unload(self) -> None:
        self._tesseract = None

    async def run(self, request: RunRequest) -> RunResult:
        tesseract = self._tesseract
        if tesseract is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/ocr":
            raise WorkerError(422, "Tesseract only handles /v1/ocr")
        if len(request.files) != 1 or request.files[0].field != "file":
            raise WorkerError(422, "Send exactly one image part named file")

        data = request.files[0].data
        if len(data) > MAX_UPLOAD_BYTES:
            raise WorkerError(413, "The image exceeds 10 MiB")

        try:
            result = await tesseract.recognize(data)
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("recognition failed")
            raise WorkerError(502, "Tesseract recognition failed or timed out") from exc

        model = self.model or request.model
        body = json.dumps(
            {"text": result.text, "confidence": result.confidence, "model": model},
            ensure_ascii=False,
        )
        return RunResult(body=body.encode("utf-8"), media_type="application/json")
