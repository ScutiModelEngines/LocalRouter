"""The whisper :class:`Worker`: faster-whisper on the CPU, from files under the weights volume.

``load`` maps the catalog's ``quant`` to a faster-whisper ``compute_type``
(``int8`` default, ``float32`` the other CPU build) and decodes nothing until
``run``. ``run`` decodes the uploaded audio with PyAV to 16 kHz mono float32 —
any container ffmpeg reads — transcribes it in a thread and answers in one of
the OpenAI transcription shapes (``json`` default, ``text``, ``verbose_json``).
An English-only model (``*.en``) refuses every other language, like the old
STT_Whisper_Model service. Model errors are logged, never sent: they can hold
paths.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from worker_common import RunRequest, RunResult, Worker, WorkerError
from worker_common.audio import decode_audio as _decode_audio

_log = logging.getLogger(__name__)

FORMATS = ("json", "text", "verbose_json")


class WhisperWorker(Worker):
    """One faster-whisper model, CPU only, one transcription at a time (the
    base package holds the lock; CTranslate2 already uses every core)."""

    slot = "transcription"

    def __init__(self) -> None:
        super().__init__()
        self._model: Any = None
        self._threads = 0  # 0 = faster-whisper's default (all cores)

    async def load(self, path: str, options: dict[str, Any]) -> None:
        from faster_whisper import WhisperModel

        quant = str(options.get("quant") or "int8")
        compute_type = quant if quant in ("int8", "float32") else "int8"
        threads = options.get("cpu_threads")
        self._threads = int(threads) if isinstance(threads, (int, float)) and int(threads) > 0 else 0

        def build() -> Any:
            return WhisperModel(
                path,
                device="cpu",
                compute_type=compute_type,
                cpu_threads=self._threads,
                local_files_only=True,
            )

        try:
            self._model = await asyncio.to_thread(build)
        except OSError as exc:
            # missing or unreadable weights: the router tells the operator to press Download
            raise WorkerError(409, f"weights missing under {path}") from exc
        except Exception as exc:
            _log.exception("whisper load failed")
            raise WorkerError(503, "whisper failed to load") from exc

    async def unload(self) -> None:
        self._model = None

    def _language(self, name: str) -> str | None:
        """``auto`` and empty mean detect; a ``.en`` model refuses every other language."""
        if name in ("", "auto"):
            return None
        model_name = str(self.options.get("quant_model") or self.model or "")
        if model_name.endswith(".en") and name != "en":
            raise WorkerError(422, f"{model_name} only knows English; use a multilingual model for {name!r}")
        return name

    async def run(self, request: RunRequest) -> RunResult:
        if self._model is None:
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
        language = self._language(form.get("language", "auto"))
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

        audio = await asyncio.to_thread(_decode_audio, file.data)
        model = self._model
        words = response_format == "verbose_json"

        def transcribe() -> tuple[list[Any], Any]:
            segments, info = model.transcribe(
                audio,
                language=language,
                beam_size=max(beam_size, 1),
                word_timestamps=words,
                temperature=temperature,
                vad_filter=bool(form.get("vad_filter")),
            )
            return list(segments), info

        try:
            segments, info = await asyncio.to_thread(transcribe)
        except WorkerError:
            raise
        except Exception as exc:
            _log.exception("transcription failed")
            raise WorkerError(502, "transcription failed") from exc

        if response_format == "text":
            return RunResult(
                body="".join(segment.text for segment in segments).strip().encode("utf-8"),
                media_type="text/plain; charset=utf-8",
            )
        payload: dict[str, Any] = {
            "text": "".join(segment.text for segment in segments).strip(),
            "language": getattr(info, "language", None) or language or "unknown",
            "duration": round(float(getattr(info, "duration", 0.0) or 0.0), 2),
        }
        if response_format == "verbose_json":
            payload["segments"] = [
                {
                    "id": index,
                    "start": round(segment.start, 2),
                    "end": round(segment.end, 2),
                    "text": segment.text.strip(),
                    "words": [
                        {"start": round(word.start, 2), "end": round(word.end, 2), "word": word.word.strip()}
                        for word in (segment.words or [])
                    ],
                }
                for index, segment in enumerate(segments)
            ]
        return RunResult(
            body=(json_dumps(payload)).encode("utf-8"),
            media_type="application/json",
        )


def json_dumps(payload: dict[str, Any]) -> str:
    """Compact JSON without importing json into the hot path name space twice."""
    import json

    return json.dumps(payload, ensure_ascii=False)
