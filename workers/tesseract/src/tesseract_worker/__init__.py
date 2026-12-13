"""LocalRouter tesseract worker: the scuti_ocr_tesseract library on CPU, serving ``/v1/ocr``.

Loaded by the worker base package (:mod:`worker_common`), which owns the HTTP
contract; this package only knows the library and the OCR request fields.
Run as a module: ``python -m tesseract_worker``.
"""

from .worker import TesseractWorker

__all__ = ["TesseractWorker"]
