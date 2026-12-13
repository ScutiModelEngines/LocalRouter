"""Admin slots, connections, and engines router."""

import asyncio
import base64
import json
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from ..auth import require_admin
from ..core.errors import BackendRejected, BackendUnavailable, Conflict, Invalid, NotFound, RouterError
from ..core.local_url import REFUSED, is_local_url
from ..core.records import SLOTS, BackendRef, SlotConfig
from ..core.run import RunFile, RunRequest, RunResult
from ..core.types import ChatRequest, Message, TextPart, collect
from ..routing.slots import SlotService
from .text_cleanup import TEXT_LIMIT

router = APIRouter(prefix="/admin")


def _services(request: Request):
    return request.app.state.services


async def _body(request: Request) -> dict:
    raw = await request.body()
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise Invalid("Body must be a JSON object") from None
    if not isinstance(body, dict):
        raise Invalid("Body must be a JSON object")
    return body


def _slot_row(config: SlotConfig, active: bool) -> dict:
    return {
        "name": config.name,
        "model": config.model,
        "quant": config.quant,
        "engine": config.engine,
        "backends": [
            {"kind": ref.kind, "connection_id": ref.connection_id, "remote_model": ref.remote_model}
            for ref in config.backends
        ],
        "active": active,
    }


def _connection_row(connection) -> dict:
    return {
        "id": connection.id,
        "name": connection.name,
        "url": connection.url,
        "has_token": bool(connection.token),
    }


def _parse_backends(raw) -> tuple[BackendRef, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise Invalid("backends must be a list")
    backends: list[BackendRef] = []
    for item in raw:
        if not isinstance(item, dict):
            raise Invalid("Each backend must be an object")
        kind = item.get("kind")
        if kind not in ("local", "connection"):
            raise Invalid("A backend kind must be 'local' or 'connection'")
        connection_id = item.get("connection_id")
        if kind == "connection":
            if not isinstance(connection_id, int):
                raise Invalid("A connection backend needs a connection id")
        else:
            connection_id = None
        remote_model = item.get("remote_model") or ""
        if not isinstance(remote_model, str):
            raise Invalid("remote_model must be a string")
        backends.append(BackendRef(kind, connection_id, remote_model))
    return tuple(backends)


@router.get("/slots")
async def list_slots(request: Request) -> list[dict]:
    await require_admin(request)
    services = _services(request)
    slots: SlotService = services.slots
    saved = await asyncio.to_thread(services.store.slots)
    active = slots.snapshot()
    rows = []
    for name in SLOTS:
        config = saved.get(name) or SlotConfig(name)
        rows.append(_slot_row(config, name in active))
    return rows


@router.put("/slots/{slot}")
async def put_slot(request: Request, slot: str) -> dict:
    await require_admin(request)
    services = _services(request)
    body = await _body(request)

    model = body.get("model")
    if model is not None and not isinstance(model, str):
        raise Invalid("model must be a string")
    quant = body.get("quant")
    if quant is not None and not isinstance(quant, str):
        raise Invalid("quant must be a string")
    engine = body.get("engine")
    if engine is not None and not isinstance(engine, str):
        raise Invalid("engine must be a string")

    config = SlotConfig(
        name=slot,
        model=model,
        quant=quant,
        engine=engine,
        backends=_parse_backends(body.get("backends")),
    )
    saved = await services.slots.set(config)
    return _slot_row(saved, True)


@router.delete("/slots/{slot}")
async def delete_slot(request: Request, slot: str) -> dict:
    await require_admin(request)
    services = _services(request)
    await services.slots.clear(slot)
    return {"ok": True}


_TEST_ROUTES = {
    "decision": "/v1/systemone",
    "cleanup": "/v1/text/cleanup",
    "embedding": "/v1/embeddings",
    "speech": "/v1/audio/speech",
    "transcription": "/v1/audio/transcriptions",
    "ocr": "/v1/ocr",
    "image": "/v1/images/generations",
    "rerank": "/v1/rerank",
}
_MAX_TEST_BODY = 25 * 1024 * 1024


class _TestUploadTooLarge(MultiPartException):
    pass


async def _bounded_test_body(request: Request) -> AsyncIterator[bytes]:
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > _MAX_TEST_BODY:
                raise _TestUploadTooLarge("Body exceeds 25 MB")
            yield chunk
    except ClientDisconnect as error:
        raise MultiPartException("Upload was interrupted") from error


async def _test_run_request(slot: str, form, text: str | None) -> RunRequest:
    route = _TEST_ROUTES[slot]
    if slot in ("transcription", "ocr"):
        file = form.get("file")
        if not isinstance(file, StarletteUploadFile) or file.size == 0:
            raise Invalid(f"A non-empty file is required for the {slot} test")
        upload = RunFile("file", file.filename or "upload", file.content_type or "application/octet-stream",
                         await file.read())
        fields = {"response_format": "json"} if slot == "transcription" else {}
        return RunRequest(route, None, form=fields, files=(upload,))

    if slot == "decision":
        try:
            payload = json.loads(text)
        except (ValueError, RecursionError):
            raise Invalid("text must be a JSON object") from None
        if not isinstance(payload, dict):
            raise Invalid("text must be a JSON object")
        payload.pop("model", None)
    elif slot == "cleanup":
        if len(text) > TEXT_LIMIT:
            raise Invalid(f"text must be at most {TEXT_LIMIT} characters")
        if any(char.isalpha() and ord(char) > 127 for char in text):
            raise Invalid("Only English text is supported")
        payload = {"text": text, "styling": "casual", "structure": "prose", "context": "general"}
    elif slot == "embedding":
        payload = {"input": text}
    elif slot == "rerank":
        raw_documents = form.get("documents")
        if not isinstance(raw_documents, str):
            raise Invalid("documents must be a text field")
        documents = [line for line in raw_documents.splitlines() if line.strip()]
        if not 1 <= len(documents) <= 1000:
            raise Invalid("Enter 1 to 1000 non-blank documents, one per line")
        payload = {"query": text, "documents": documents, "return_documents": True}
    elif slot == "speech":
        voice = form.get("voice")
        if not isinstance(voice, str) or not voice.strip():
            raise Invalid("voice is required for the speech test")
        if len(text) > 5000:
            raise Invalid("text must be at most 5000 characters")
        payload = {"input": text, "voice": voice.strip(), "response_format": "wav"}
    else:  # image
        if len(text) > 1000:
            raise Invalid("text must be at most 1000 characters")
        payload = {"prompt": text, "n": 1, "response_format": "b64_json"}
    return RunRequest(route, None, json=payload)


def _test_output(slot: str, result: RunResult) -> dict:
    if not 200 <= result.status < 300:
        raise BackendUnavailable(f"Test backend returned HTTP {result.status}")
    media_type = result.media_type.split(";", 1)[0].strip().lower()
    try:
        if slot == "speech":
            if not media_type.startswith("audio/") or not result.body:
                raise ValueError
            return {"media_type": media_type, "audio_base64": base64.b64encode(result.body).decode("ascii")}
        if slot == "embedding":
            vector = json.loads(result.body)["data"][0]["embedding"]
            if not isinstance(vector, list) or not vector:
                raise ValueError
            return {"media_type": "text/plain", "text": f"Dimensions: {len(vector)}; first 8: {vector[:8]}"}
        if slot == "rerank":
            results = json.loads(result.body)["results"]
            output = [f"{rank}. {r['relevance_score']:.3f}  {r['document']['text']}" for rank, r in enumerate(results, 1)]
            return {"media_type": "text/plain", "text": "\n".join(output)}
        if slot == "image":
            image = json.loads(result.body)["data"][0]["b64_json"]
            if not isinstance(image, str) or not image:
                raise ValueError
            return {"media_type": "image/png", "image_base64": image}
        if slot in ("transcription", "ocr"):
            payload = json.loads(result.body)
            text = payload.get("text")
            image = payload.get("image_base64") if slot == "ocr" else None
            if not isinstance(text, str) and not isinstance(image, str):
                raise ValueError
            return {"media_type": "text/plain", "text": text if isinstance(text, str) else None,
                    "image_base64": image if isinstance(image, str) else None}
        return {"media_type": media_type, "text": result.body.decode("utf-8")}
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError):
        raise BackendUnavailable("Test backend returned an invalid response") from None


@router.post("/slots/{slot}/test")
async def test_slot(request: Request, slot: str) -> dict:
    await require_admin(request)
    if slot != "chat" and slot not in _TEST_ROUTES:
        raise NotFound(f"Slot {slot!r} does not support test calls")
    services = _services(request)
    if slot not in services.slots.snapshot():
        raise NotFound(f"Slot {slot!r} is empty or inactive")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise Invalid("Slot tests require multipart/form-data")
    try:
        content_length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise Invalid("Invalid Content-Length") from None
    if content_length > _MAX_TEST_BODY:
        raise RouterError(413, "payload_too_large", "Body exceeds 25 MB")
    parser = MultiPartParser(request.headers, _bounded_test_body(request), max_files=1, max_fields=10)
    try:
        form = await parser.parse()
    except _TestUploadTooLarge as error:
        raise RouterError(413, "payload_too_large", "Body exceeds 25 MB") from error
    except (MultiPartException, MultipartParseError) as error:
        raise Invalid("Invalid multipart upload") from error

    try:
        text = form.get("text")
        if slot not in ("transcription", "ocr") and (not isinstance(text, str) or not text.strip()):
            raise Invalid(f"text is required for the {slot} test")
        payload = (ChatRequest(None, (Message("user", (TextPart(text),)),), max_tokens=256)
                   if slot == "chat" else await _test_run_request(slot, form, text))
    finally:
        await form.close()

    started = time.perf_counter()
    try:
        if slot == "chat":
            backend, events = await services.dispatcher.chat(payload)
            reply = await collect(events)
            output = {"media_type": "text/plain",
                      "text": "".join(p.text for p in reply.parts if isinstance(p, TextPart))}
        else:
            backend, result = await services.dispatcher.run(slot, payload)
            output = _test_output(slot, result)
    except BackendRejected as error:
        if error.status in (401, 403):  # the page would read this as its own session ending
            raise BackendUnavailable(error.message) from error
        raise
    return {"backend": backend, "ms": int((time.perf_counter() - started) * 1000),
            "text": None, "audio_base64": None, "image_base64": None, **output}


@router.get("/connections")
async def list_connections(request: Request) -> list[dict]:
    await require_admin(request)
    connections = await asyncio.to_thread(_services(request).store.connections)
    return [_connection_row(connection) for connection in connections]


@router.post("/connections")
async def create_connection(request: Request) -> dict:
    await require_admin(request)
    body = await _body(request)
    name = body.get("name")
    url = body.get("url")
    token = body.get("token")
    if not isinstance(name, str) or not name.strip():
        raise Invalid("Missing connection name")
    if not isinstance(url, str) or not url.strip():
        raise Invalid("Missing connection url")
    if not is_local_url(url.strip()):
        raise Invalid(REFUSED)
    if token is not None and not isinstance(token, str):
        raise Invalid("token must be a string")
    store = _services(request).store
    connection = await asyncio.to_thread(store.add_connection, name.strip(), url.strip(), token or None)
    return _connection_row(connection)


@router.put("/connections/{connection_id}")
async def update_connection(request: Request, connection_id: int) -> dict:
    await require_admin(request)
    body = await _body(request)
    name = body.get("name")
    url = body.get("url")
    token = body.get("token")
    if not isinstance(name, str) or not name.strip():
        raise Invalid("Missing connection name")
    if not isinstance(url, str) or not url.strip():
        raise Invalid("Missing connection url")
    if not is_local_url(url.strip()):
        raise Invalid(REFUSED)
    if token is not None and not isinstance(token, str):
        raise Invalid("token must be a string")
    store = _services(request).store
    connection = await asyncio.to_thread(
        store.update_connection, connection_id, name.strip(), url.strip(), token)
    return _connection_row(connection)


@router.delete("/connections/{connection_id}")
async def delete_connection(request: Request, connection_id: int) -> dict:
    await require_admin(request)
    services = _services(request)
    saved = await asyncio.to_thread(services.store.slots)
    for config in saved.values():
        for ref in config.backends:
            if ref.kind == "connection" and ref.connection_id == connection_id:
                raise Conflict(f"Slot {config.name!r} uses this connection; clear the slot first")
    await asyncio.to_thread(services.store.delete_connection, connection_id)
    return {"ok": True}


@router.get("/engines")
async def list_engines(request: Request) -> list[dict]:
    await require_admin(request)
    services = _services(request)
    rows = []
    for name, engine in services.engines.items():
        row: dict = {"name": name, "healthy": False}
        if hasattr(engine, "statuses"):
            try:
                workers = await engine.statuses()
                row["healthy"] = all(status["healthy"] for status in workers)
                row["workers"] = workers
            except Exception:  # noqa: BLE001 - a broken engine reports as unhealthy
                pass
        else:
            try:
                row["healthy"] = await engine.health()
            except Exception:  # noqa: BLE001 - a broken engine reports as unhealthy
                pass
        rows.append(row)
    return rows
