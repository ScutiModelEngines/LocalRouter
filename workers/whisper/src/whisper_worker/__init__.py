"""LocalRouter whisper worker: faster-whisper on CPU, serving ``/v1/audio/transcriptions``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows faster-whisper and the transcription shapes.
Run as a module: ``python -m whisper_worker``.
"""

from .worker import WhisperWorker

__all__ = ["WhisperWorker"]
