"""HTTP layer of the worker contract: the only code that knows multipart and status codes.

``create_app(worker)`` builds the FastAPI app for the four contract endpoints.
Each one maps a :class:`~worker_common.contract.Worker` method onto statuses:

- ``GET  /health``  200 ``{"status","slot","loaded"}``
- ``POST /load``    200 ``{}`` / 409 weights missing / 503 load failed / 422 bad body
- ``POST /unload``  200 ``{}``
- ``POST /run``     the result bytes and Content-Type / 503 nothing loaded / 422 bad request

While a run is in flight ``/load`` and ``/unload`` return 503, so the router
retries instead of unloading a model mid-decode. Errors are always
``{"error": {"message": "..."}}`` and the message comes from a
:class:`WorkerError`; anything unexpected becomes a bare 502 without its text.
"""

from __future__ import annotations

import json
import os
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import FormData

from .contract import RunFile, RunRequest, Worker, WorkerError

MODELS_DIR = os.environ.get("SERVICE_MODELS_DIR", "/models")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message}}, status_code=status)


def _safe_weight_path(raw: str) -> str:
    """Resolve ``raw`` under the weights volume, refusing escapes outside it."""
    root = os.path.realpath(MODELS_DIR)
    target = os.path.realpath(os.path.join(root, raw))
    if target != root and not target.startswith(root + os.sep):
        raise WorkerError(422, "model path escapes the weights volume")
    return target


def create_app(worker: Worker) -> FastAPI:
    """Build the FastAPI app serving the contract for one worker instance."""
    app = FastAPI(docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health() -> JSONResponse:
        loaded = None
        if worker.model is not None:
            loaded = {"model": worker.model, "quant": worker.quant}
        return JSONResponse({"status": "ok", "slot": worker.slot, "loaded": loaded})

    @app.post("/load")
    async def load(request: Request) -> Response:
        try:
            body: dict[str, Any] = await request.json()
        except (json.JSONDecodeError, ValueError):
            return _error(422, "load body is not JSON")
        if not isinstance(body, dict):
            return _error(422, "load body must be an object")
        model = body.get("model")
        path = body.get("path")
        if not isinstance(model, str) or not isinstance(path, str) or not path:
            return _error(422, "load needs model and path")
        if worker._lock.locked():
            return _error(503, "a run is in progress")
        quant = body.get("quant")
        options = body.get("options")
        if not isinstance(options, dict):
            options = {}
        async with worker._lock:
            try:
                await worker.load(_safe_weight_path(path), options)
            except WorkerError as exc:
                return _error(exc.status, exc.message)
            worker.model = model
            worker.quant = quant if isinstance(quant, str) else None
            worker.options = options
        return JSONResponse({})

    @app.post("/unload")
    async def unload() -> Response:
        if worker._lock.locked():
            return _error(503, "a run is in progress")
        async with worker._lock:
            try:
                await worker.unload()
            except WorkerError as exc:
                return _error(exc.status, exc.message)
            worker.model = None
            worker.quant = None
            worker.options = {}
        return JSONResponse({})

    async def parse_run(form: FormData) -> RunRequest | Response:
        meta_raw = form.get("meta")
        if not isinstance(meta_raw, str):
            return _error(422, "multipart needs a text part named meta")
        try:
            meta: dict[str, Any] = json.loads(meta_raw)
        except (ValueError, RecursionError):
            return _error(422, "meta part is not JSON")
        if not isinstance(meta, dict):
            return _error(422, "meta part must be an object")
        route = meta.get("route")
        model = meta.get("model")
        if not isinstance(route, str) or not isinstance(model, str):
            return _error(422, "meta needs route and model")
        json_body = meta.get("json")
        if json_body is not None and not isinstance(json_body, dict):
            return _error(422, "meta.json must be an object")
        form_fields = meta.get("form") or {}
        if not isinstance(form_fields, dict):
            return _error(422, "meta.form must be an object")
        files: list[RunFile] = []
        for key in form:
            upload = form[key]
            if hasattr(upload, "read"):
                files.append(
                    RunFile(
                        field=key,
                        filename=upload.filename or "",
                        media_type=upload.content_type or "application/octet-stream",
                        data=await upload.read(),
                    )
                )
        return RunRequest(
            route=route,
            model=model,
            json=json_body,
            form={str(k): str(v) for k, v in form_fields.items()},
            files=tuple(files),
        )

    async def run_locked(payload: RunRequest) -> Response:
        if worker.model is None:
            return _error(503, "nothing loaded")
        if worker.model != payload.model:
            return _error(503, "requested model is no longer loaded")
        try:
            result = await worker.run(payload)
        except WorkerError as exc:
            return _error(exc.status, exc.message)
        except Exception:
            return _error(502, "worker failed")
        return Response(content=result.body, media_type=result.media_type, status_code=result.status)

    @app.post("/run")
    async def run(request: Request) -> Response:
        # Embed and rerank use only the meta field. Queued requests wait before their body is parsed.
        if worker.slot in ("embedding", "rerank"):
            content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if content_type != "multipart/form-data":
                return _error(422, "run needs multipart/form-data")
            async with worker._lock:
                async with request.form(max_files=0, max_fields=1, max_part_size=32 * 1024 * 1024) as form:
                    payload = await parse_run(form)
                return await run_locked(payload) if isinstance(payload, RunRequest) else payload

        async with request.form(max_part_size=32 * 1024 * 1024) as form:
            payload = await parse_run(form)
        if isinstance(payload, Response):
            return payload
        async with worker._lock:
            return await run_locked(payload)

    return app


def serve(worker: Worker) -> None:
    """Run the worker forever on 0.0.0.0:8000 (container port; never published)."""
    import uvicorn

    uvicorn.run(create_app(worker), host="0.0.0.0", port=int(os.environ.get("SERVICE_PORT", "8000")))
