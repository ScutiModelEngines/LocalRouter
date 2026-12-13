"""LocalRouter paradee worker: the scuti_tts_paradee library on CPU, serving ``/v1/audio/speech``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the library and the synthesis request shape.
Run as a module: ``python -m paradee_worker``.
"""

from .worker import ParadeeWorker

__all__ = ["ParadeeWorker"]
