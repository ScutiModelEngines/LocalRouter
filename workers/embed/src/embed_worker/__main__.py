"""Start the embed worker with ``python -m embed_worker``."""

from worker_common import serve

from .worker import EmbedWorker

if __name__ == "__main__":
    serve(EmbedWorker())
