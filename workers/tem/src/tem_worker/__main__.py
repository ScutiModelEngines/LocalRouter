"""Start the TEM worker with python -m tem_worker."""

from worker_common import serve

from .worker import TemWorker

if __name__ == "__main__":
    serve(TemWorker())
