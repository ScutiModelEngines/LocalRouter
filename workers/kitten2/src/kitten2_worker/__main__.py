"""Start the Kitten2 worker with python -m kitten2_worker."""

from worker_common import serve

from .worker import Kitten2Worker

if __name__ == "__main__":
    serve(Kitten2Worker())
