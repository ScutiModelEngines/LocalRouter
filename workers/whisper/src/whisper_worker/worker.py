"""LocalRouter's whisper worker: a thin adapter over the scuti_stt_whisper library.

``load`` builds a library ``Whisper`` from the weights folder (int8 or float32,
CPU, English-only when the catalog model is ``*.en``); ``run`` hands the
uploaded file bytes to ``Whisper.transcribe`` and shapes the ``Transcript``
into one of the OpenAI transcription forms. The library decodes the audio and
guards inference; its exception text reaches the router only when the library
rejected the request (the 422 cases).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from scuti_stt_whisper import Whisper
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

FORMATS = ("json", "text", "verbose_json")


class WhisperWorker(Worker):
    """One scuti_stt_whisper model, CPU only, one transcription at a time (the
    library guards inference; CTranslate2 already uses every core)."""

    slot = "transcription"

    def __init__(self) -> None:
        super().__init__()
        self._whisper: Whisper | None = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = str(options.get("quant") or "int8")
        build = quant if quant in ("int8", "float32") else "int8"
        threads = options.get("cpu_threads")
        cpu_threads = int(threads) if isinstance(threads, (int, float)) and int(threads) > 0 else 0
        english_only = str(options.get("quant_model") or "").endswith(".en")
        try:
            self._whisper = await Whisper.load(
                path,
                build,
                cpu_threads=cpu_threads,
                english_only=english_only,
            )
        except FileNotFoundError as exc:
            # missing weights: the router tells the operator to press Download
            raise WorkerError(409, f"weights missing under {path}") from exc
        except RuntimeError as exc:
            _log.exception("whisper load failed")
            raise WorkerError(503, "whisper failed to load") from exc

    async def unload(self) -> None:
        self._whisper = None

    async def run(self, request: RunRequest) -> RunResult:
        whisper = self._whisper
        if whisper is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/audio/transcriptions":
            raise WorkerError(422, f"unknown route {request.route!r}")
        if not request.files:
            raise WorkerError(422, "multipart needs a file part named file")
        file = request.files[0]
        form = request.form
        response_format = form.get("response_format", "json")
        if response_format not in FORMATS:
            raise WorkerError(422, f"response_format must be one of {', '.join(FORMATS)}")
        try:
            beam_size = int(form.get("beam_size", "1"))
        except ValueError as exc:
            raise WorkerError(422, "beam_size must be an integer") from exc
        temperature = 0.0
        raw_temperature = form.get("temperature")
        if raw_temperature:
            try:
                temperature = float(raw_temperature)
            except ValueError as exc:
                raise WorkerError(422, "temperature must be a number") from exc

        try:
            transcript = await whisper.transcribe(
                file.data,
                language=form.get("language"),
                beam_size=beam_size,
                temperature=temperature,
                word_timestamps=response_format == "verbose_json",
                vad_filter=bool(form.get("vad_filter")),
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
                    "start": round(segment.start, 2),
                    "end": round(segment.end, 2),
                    "text": segment.text,
                    "words": [
                        {"start": round(word.start, 2), "end": round(word.end, 2), "word": word.word}
                        for word in segment.words
                    ],
                }
                for segment in transcript.segments
            ]
        return RunResult(
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            media_type="application/json",
        )
