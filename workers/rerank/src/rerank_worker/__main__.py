from rerank_worker.worker import RerankWorker
from worker_common.serve import serve

if __name__ == "__main__":
    serve(RerankWorker())
