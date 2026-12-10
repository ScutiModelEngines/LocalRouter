"""Start the worker HTTP server."""

from worker_common import serve

from .worker import TesseractWorker

if __name__ == "__main__":
    serve(TesseractWorker())
