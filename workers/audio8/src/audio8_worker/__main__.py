"""Start the Audio8 worker with python -m audio8_worker."""

from worker_common import serve

from .worker import Audio8Worker

if __name__ == "__main__":
    serve(Audio8Worker())
