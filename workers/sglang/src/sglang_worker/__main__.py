"""Start the SGLang OCR worker with python -m sglang_worker."""

from worker_common import serve

from .worker import SGLangWorker

if __name__ == "__main__":
    serve(SGLangWorker())
