"""LocalRouter tem worker: the scuti_img_tem library on the GPU, serving ``/v1/images/generations``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the library and the image request fields.
Run as a module: ``python -m tem_worker``.
"""

from .worker import TemWorker

__all__ = ["TemWorker"]
