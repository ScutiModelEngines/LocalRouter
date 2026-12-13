"""Baidu Unlimited OCR 2 behind the LocalRouter worker contract (NVIDIA GPU), using the scuti_ocr_sglang library for the server command, environment and HTTP client."""

from .worker import SGLangWorker

__all__ = ["SGLangWorker"]
