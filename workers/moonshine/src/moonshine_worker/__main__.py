"""Start the Moonshine worker with ``python -m moonshine_worker``."""

from worker_common import serve

from .worker import MoonshineWorker

if __name__ == "__main__":
    serve(MoonshineWorker())
