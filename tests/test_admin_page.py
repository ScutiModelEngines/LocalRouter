"""Admin page additions: slot test calls, speed options, and their way to the engines."""

import asyncio
import json

import httpx
import pytest

from localrouter.core.errors import BackendRejected
from localrouter.core.records import Build, ModelEntry, Requirements
from localrouter.core.run import RunResult
from localrouter.core.types import ChatRequest, Message, TextPart
from localrouter.engines.ollama import OllamaEngine
from localrouter.engines.worker import WorkerEngine

OPTIONS = "/admin/models/tiny/options"


def _test(router, slot, data=None, files=None, headers=None):
    # `files` alone makes httpx send multipart, as the page does with FormData.
    parts = [(key, (None, value)) for key, value in (data or {}).items()] + list((files or {}).items())
    return router.client.post(f"/admin/slots/{slot}/test", files=parts or [("x", (None, ""))],
                              headers=router.admin if headers is None else headers)


def test_chat_test_call_and_its_refusals(router):
    assert _test(router, "chat", {"text": "hello"}).status_code == 404  # empty slot
    router.fill_chat()
    reply = _test(router, "chat", {"text": "hello"}).json()
    assert reply["backend"] == "local:ollama" and reply["text"] == "hi" and reply["audio_base64"] is None
    assert router.engine.requests[-1].max_tokens == 256
    assert _test(router, "chat", {"text": "hello"}, headers={}).status_code == 401
    assert _test(router, "chat", {"text": "  "}).status_code == 422
    assert _test(router, "video", {"text": "x"}).status_code == 404
    big = {"file": ("big.bin", b"0" * (26 * 1024 * 1024))}
    assert _test(router, "chat", {"text": "x"}, files=big).status_code == 413


def test_backend_auth_failure_does_not_look_like_a_lost_session(router):
    router.fill_chat()
    router.engine.events = [BackendRejected(401, "Connection box refused the request (401)")]
    reply = _test(router, "chat", {"text": "hello"})
    assert reply.status_code == 502 and "box" in reply.json()["detail"]


@pytest.mark.parametrize("slot,data,files,result,expected", [
    ("speech", {"text": "hi", "voice": "Alfred"}, None, RunResult(b"RIFF", "audio/wav"),
     {"audio_base64": "UklGRg=="}),
    ("embedding", {"text": "hi"}, None,
     RunResult(json.dumps({"data": [{"embedding": [1.0] * 10}]}).encode(), "application/json"),
     {"text": f"Dimensions: 10; first 8: {[1.0] * 8}"}),
    ("ocr", None, {"file": ("a.png", b"png", "image/png")}, RunResult(b'{"text":"read"}', "application/json"),
     {"text": "read"}),
    ("image", {"text": "a cat"}, None, RunResult(b'{"data":[{"b64_json":"QUJD"}]}', "application/json"),
     {"image_base64": "QUJD"}),
])
def test_run_slots_shape_the_request_and_reply(router, monkeypatch, slot, data, files, result, expected):
    sent = []

    async def run(name, request):
        sent.append(request)
        return "local:x", result

    monkeypatch.setattr(router.services.slots, "snapshot", lambda: {slot: None})
    monkeypatch.setattr(router.services.dispatcher, "run", run)
    reply = _test(router, slot, data, files).json()
    assert {key: reply[key] for key in expected} == expected
    assert sent[0].model is None and (sent[0].files if files else sent[0].json)


def test_options_save_validate_and_remove(router):
    query = {"params": {"engine": "ollama"}, "headers": router.admin}
    assert router.client.get(OPTIONS, params={"engine": "ollama"}).status_code == 401
    keys = [field["key"] for field in router.client.get(OPTIONS, **query).json()["fields"]]
    assert keys == ["num_gpu", "num_thread", "num_ctx", "num_batch"]

    def put(values):
        return router.client.put(OPTIONS, json={"engine": "ollama", "values": values}, headers=router.admin)

    assert put({"num_gpu": 0, "num_ctx": 2048}).status_code == 200
    assert router.client.get(OPTIONS, **query).json()["values"] == {"num_gpu": 0, "num_ctx": 2048}
    for bad in ({"num_ctx": 1}, {"num_gpu": True}, {"num_gpu": "1"}, {"nope": 1}):
        assert put(bad).status_code == 422, bad
    assert put({"num_gpu": None, "num_ctx": 4096}).json()["values"] == {"num_ctx": 4096}
    models = router.client.get("/admin/models", headers=router.admin).json()["models"]
    assert models[0]["builds"][0]["has_options"] is True


@pytest.mark.parametrize("saved", [{}, {"num_ctx": 2048, "num_gpu": 5}])
def test_ollama_sends_saved_options_at_load_and_in_chat(saved):
    entry = ModelEntry("m", "M", "chat", "o/r", frozenset(), (Build("q", 1, "", {"ollama": {}}, Requirements()),))
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, text=json.dumps({"done": True}) + "\n")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            engine = OllamaEngine(client, lambda: "http://ollama", lambda model, name: dict(saved))
            await engine.load(entry, "q")
            ask = ChatRequest(None, (Message("user", (TextPart("hi"),)),), temperature=0.5)
            async for _ in engine.backend(entry, "q").chat(ask):
                pass

    asyncio.run(go())
    load, chat = bodies
    assert load.get("options") == (saved or None)
    assert chat["options"] == {**saved, "temperature": 0.5}


@pytest.mark.parametrize("service,threads", [("whisper", 6), ("piper", None)])
def test_worker_load_gets_threads_only_for_whisper(tmp_path, service, threads):
    build = {"service": service, "repo": "org/w", "files": "a.bin", "path": "org/w"}
    entry = ModelEntry("w", "W", "transcription", "org/w", frozenset(),
                       (Build("q", 1, "", {"worker": build}, Requirements()),))
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            engine = WorkerEngine(client, tmp_path, {"w": entry}, lambda name: "",
                                  lambda model, name: {"cpu_threads": 6})
            await engine.load(entry, "q")

    asyncio.run(go())
    assert bodies[0]["options"].get("cpu_threads") == threads
