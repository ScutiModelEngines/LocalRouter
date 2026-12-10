"""Base package for LocalRouter sidecar workers.

A worker is one small HTTP service per dependency set (faster-whisper, and later
exactly the like). This package implements the whole worker contract exactly
once — endpoints, multipart parsing, status codes, the one-model lock — so a
worker subclass never sees FastAPI types. It is the only place that knows
multipart and status codes; the router's worker engine is its only client.

The request and result types mirror ``localrouter.core.run`` (Task 4A) by
hand, field for field, because workers install only this package and the
whisper library — never the router itself. Keep the two in step.
"""

from .contract import RunFile, RunRequest, RunResult, Worker, WorkerError
from .serve import create_app, serve

__all__ = [
    "RunFile",
    "RunRequest",
    "RunResult",
    "Worker",
    "WorkerError",
    "create_app",
    "serve",
]
