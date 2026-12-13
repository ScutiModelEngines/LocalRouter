"""LocalRouter's PaddleOCR worker: a thin adapter over the scuti_ocr_paddle library.

``load`` builds a library ``PaddleOcr`` from the weights folder (the ppocrv5-cpu
build, CPU only); ``run`` hands the image bytes to ``PaddleOcr.recognize`` and
returns its JSON result. The library validates the image and guards inference;
its exception text reaches the router only when the library rejected the image
(the 422 cases).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from scuti_ocr_paddle import PaddleOcr
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
VL_MESSAGE = "The paddle worker is CPU-only; the paddleocr-vl build has no worker image yet"
QUANT_MESSAGE = "quant must be ppocrv5-cpu"


class PaddleOCRWorker(Worker):
    """One active ppocrv5-cpu PaddleOcr. Serves the ppocrv5-cpu build only."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._ocr: PaddleOcr | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        if str(options.get("quant") or "") == "paddleocr-vl":
            raise WorkerError(503, VL_MESSAGE)
        # The weights path already ends with the build name (.../paddle/ppocrv5-cpu),
        # so the library gets its (folder, build) pair split off the last component.
        try:
            self._ocr = await PaddleOcr.load(Path(path).parent, Path(path).name)
        except ValueError as exc:
            raise WorkerError(422, QUANT_MESSAGE) from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, "PaddleOCR weights are missing") from exc
        except RuntimeError as exc:
            _log.exception("PaddleOCR failed to load")
            raise WorkerError(503, "PaddleOCR failed to load") from exc

    async def unload(self) -> None:
        if self._ocr is not None:
            await self._ocr.unload()
            self._ocr = None

    async def run(self, request: RunRequest) -> RunResult:
        ocr = self._ocr
        if ocr is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/ocr":
            raise WorkerError(422, "PaddleOCR only handles /v1/ocr")
        if len(request.files) != 1 or request.files[0].field != "file":
            raise WorkerError(422, "Send exactly one image part named file")

        data = request.files[0].data
        if len(data) > MAX_UPLOAD_BYTES:
            raise WorkerError(413, "The image exceeds 10 MiB")

        try:
            result = await ocr.recognize(data)
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("PaddleOCR recognition failed")
            raise WorkerError(502, "PaddleOCR recognition failed") from exc

        model = self.model or request.model
        body = json.dumps(
            {"text": result.text, "confidence": result.confidence, "model": model}, ensure_ascii=False
        )
        return RunResult(body=body.encode("utf-8"), media_type="application/json")
