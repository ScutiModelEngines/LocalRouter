"""LocalRouter's moonshine worker: a thin adapter over the scuti_stt_moonshine library.

``load`` builds a library ``Moonshine`` from the weights folder; ``run`` hands
the uploaded file bytes to ``Moonshine.transcribe`` and shapes the ``Transcript``
into one of the OpenAI transcription forms. The library decodes the audio and
guards inference; its exception text reaches the router only when the library
rejected the request (the 422 cases).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from scuti_stt_moonshine import Moonshine
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

FORMATS = ("json", "text", "verbose_json")


class MoonshineWorker(Worker):
    """One scuti_stt_moonshine model, CPU only, English-only transcription."""

    slot = "transcription"

    def __init__(self) -> None:
        super().__init__()
        self._moonshine: Moonshine | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        build = str(options.get("quant") or Path(path).name)
        try:
            self._moonshine = await Moonshine.load(path, build)
        except ValueError as exc:
            raise WorkerError(
                422, "expected a tiny or base build with float or quantized precision"
            ) from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, "Moonshine weights are missing") from exc
        except RuntimeError as exc:
            _log.exception("moonshine load failed")
            raise WorkerError(503, "Moonshine failed to load") from exc

    async def unload(self) -> None:
        self._moonshine = None

    async def run(self, request: RunRequest) -> RunResult:
        moonshine = self._moonshine
        if moonshine is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/transcriptions":
            raise WorkerError(422, f"unknown route {request.route!r}")
        file = next((file for file in request.files if file.field == "file"), None)
        if file is None:
            raise WorkerError(422, "multipart needs a file part named file")

        form = request.form
        response_format = form.get("response_format", "json")
        if response_format not in FORMATS:
            raise WorkerError(422, f"response_format must be one of {', '.join(FORMATS)}")

        try:
            transcript = await moonshine.transcribe(
                file.data, language=form.get("language")
            )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("transcription failed")
            raise WorkerError(502, "transcription failed") from exc

        if response_format == "text":
            return RunResult(
                body=transcript.text.encode("utf-8"),
                media_type="text/plain; charset=utf-8",
            )
        payload: dict[str, Any] = {
            "text": transcript.text,
            "language": transcript.language,
            "duration": transcript.duration,
        }
        if response_format == "verbose_json":
            payload["segments"] = [
                {
                    "id": segment.id,
                    "start": segment.start,
                    "end": segment.end,
                    "text": segment.text,
                    "words": [
                        {"start": word.start, "end": word.end, "word": word.word}
                        for word in segment.words
                    ],
                }
                for segment in transcript.segments
            ]
        return RunResult(
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            media_type="application/json",
        )
