"""LocalRouter embed worker: the Harrier and Gemma2 embedding libraries behind the worker contract.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the libraries and the embedding shapes.
Run as a module: ``python -m embed_worker``.
"""

from .worker import EmbedWorker

__all__ = ["EmbedWorker"]
