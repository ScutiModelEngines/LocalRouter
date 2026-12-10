"""FastAPI entry point that also starts the worker."""
from .worker import WhisperWorker
from worker_common import serve

if __name__ == "__main__":
    serve(WhisperWorker())
