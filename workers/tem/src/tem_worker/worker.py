"""LocalRouter's tem worker: a thin adapter over the scuti_img_tem library.

``load`` builds a library ``Tem`` from the weights folder (one build, GPU);
``run`` hands the prompt and ``n`` to ``Tem.generate`` and returns its PNG bytes
as base64 JSON. The library validates the prompt, class and ``n``; its
exception text reaches the router only when the library rejected the request
(the 422 cases).
"""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any

from scuti_img_tem import Tem
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

BUILD = "ema"
SIZE = "256x256"


class TemWorker(Worker):
    """Serve one TEM build at a time using the shared worker lock."""

    slot = "image"

    def __init__(self) -> None:
        super().__init__()
        self._tem: Tem | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = options.get("quant")
        if quant is not None and quant != BUILD:
            raise WorkerError(422, f"quant must be {BUILD!r}")
        try:
            tem = await Tem.load(path, build=BUILD)
        except FileNotFoundError as exc:
            raise WorkerError(409, "weights missing for the TEM build") from exc
        except RuntimeError as exc:
            _log.exception("tem load failed")
            raise WorkerError(503, "TEM failed to load") from exc
        except ValueError as exc:
            raise WorkerError(422, f"quant must be {BUILD!r}") from exc
        self._tem = tem

    async def unload(self) -> None:
        if self._tem is not None:
            await self._tem.unload()
        self._tem = None

    async def run(self, request: RunRequest) -> RunResult:
        tem = self._tem
        if tem is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/images/generations":
            raise WorkerError(422, f"unknown route {request.route!r}")

        payload = request.json or {}
        if payload.get("response_format", "b64_json") != "b64_json":
            raise WorkerError(422, 'only response_format "b64_json" is supported')
        size = payload.get("size")
        if size is not None and size != SIZE:
            raise WorkerError(422, f"TEM only makes {SIZE} images; size must be {SIZE!r}")

        try:
            images = await tem.generate(payload.get("prompt"), n=payload.get("n", 1))
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("tem generation failed")
            raise WorkerError(502, "TEM generation failed") from exc

        data = [{"b64_json": base64.b64encode(image).decode("ascii")} for image in images]
        body = json.dumps({"created": int(time.time()), "data": data}).encode("utf-8")
        return RunResult(body=body, media_type="application/json")
