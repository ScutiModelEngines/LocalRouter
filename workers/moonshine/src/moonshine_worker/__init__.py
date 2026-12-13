"""LocalRouter moonshine worker: the scuti_stt_moonshine library on CPU, serving ``/v1/audio/transcriptions``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the library and the transcription shapes.
Run as a module: ``python -m moonshine_worker``.
"""

from .worker import MoonshineWorker

__all__ = ["MoonshineWorker"]
