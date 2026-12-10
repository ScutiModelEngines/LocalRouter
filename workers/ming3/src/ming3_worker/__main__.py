"""Start the Ming3 worker with python -m ming3_worker."""

from worker_common import serve

from .worker import Ming3Worker

if __name__ == "__main__":
    serve(Ming3Worker())