"""LocalRouter piper worker: the scuti_tts_piper library on CPU, serving ``/v1/audio/speech``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the library and the speech request fields.
Run as a module: ``python -m piper_worker``.
"""

from .worker import PiperWorker

__all__ = ["PiperWorker"]
