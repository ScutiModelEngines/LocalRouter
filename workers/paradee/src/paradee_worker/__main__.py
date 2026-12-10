"""Start the Paradee worker server."""

from worker_common import serve

from .worker import ParadeeWorker

if __name__ == "__main__":
    serve(ParadeeWorker())
