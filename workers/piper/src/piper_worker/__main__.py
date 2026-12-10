"""Start the Piper worker with ``python -m piper_worker``."""

from worker_common import serve

from .worker import PiperWorker

if __name__ == "__main__":
    serve(PiperWorker())
