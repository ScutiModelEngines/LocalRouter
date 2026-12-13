from __future__ import annotations

import json
import logging
from typing import Any

from worker_common.contract import RunRequest, RunResult, Worker, WorkerError


_log = logging.getLogger(__name__)


class RerankWorker(Worker):
    slot = "rerank"

    def __init__(self) -> None:
        super().__init__()
        self._reranker: Any = None

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant_model = options.get("quant_model")
        build = options.get("quant", "bfloat16")
        if build != "bfloat16":
            raise WorkerError(422, "rerank requires the bfloat16 build")
        if quant_model not in ("Qwen/Qwen3-Reranker-0.6B", "BAAI/bge-reranker-v2-m3"):
            raise WorkerError(422, "unknown rerank quant_model")

        try:
            if quant_model == "Qwen/Qwen3-Reranker-0.6B":
                from scuti_rrk_qwen3 import Qwen3Reranker as Reranker
            else:
                from scuti_rrk_bge import BgeReranker as Reranker

            await self.unload()
            self._reranker = await Reranker.load(path, build, device="cuda")
        except WorkerError:
            raise
        except FileNotFoundError as exc:
            raise WorkerError(409, "rerank weights are missing") from exc
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except Exception as exc:
            _log.exception("rerank load failed")
            raise WorkerError(503, "rerank model failed to load") from exc

    async def unload(self) -> None:
        if self._reranker is not None:
            try:
                await self._reranker.unload()
            except Exception as exc:
                raise WorkerError(503, "rerank model failed to unload") from exc
            self._reranker = None
            self.model, self.quant, self.options = None, None, {}

    async def run(self, request: RunRequest) -> RunResult:
        if self._reranker is None:
            raise WorkerError(503, "nothing loaded")

        if request.route != "/v1/rerank":
            raise WorkerError(422, f"unknown route: {request.route}")

        if not isinstance(request.json, dict) or "query" not in request.json or "documents" not in request.json:
            raise WorkerError(422, "rerank needs query and documents")

        query = request.json["query"]
        documents = request.json["documents"]
        top_n = request.json.get("top_n")
        return_documents = request.json.get("return_documents", False)

        if not isinstance(query, str) or not isinstance(documents, list):
            raise WorkerError(422, "invalid query or documents")
        if len(documents) > 1000:
            raise WorkerError(422, "too many documents")
        if not all(isinstance(document, str) for document in documents):
            raise WorkerError(422, "documents must contain only strings")
        if not isinstance(return_documents, bool):
            raise WorkerError(422, "return_documents must be a boolean")

        try:
            result = await self._reranker.rerank(query, documents, top_n=top_n)
        except ValueError as exc:
            raise WorkerError(422, str(exc))
        except Exception as exc:
            _log.exception("rerank failed")
            raise WorkerError(502, "inference failed") from exc

        response_data = {
            "model": request.model,
            "results": [],
            "usage": {"total_tokens": result.tokens},
            "truncated": result.truncated,
        }

        for r in result.results:
            res_item = {"index": r.index, "relevance_score": r.score}
            if return_documents:
                res_item["document"] = {"text": documents[r.index]}
            response_data["results"].append(res_item)

        return RunResult(
            body=json.dumps(response_data).encode("utf-8"),
            media_type="application/json",
        )
