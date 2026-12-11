"""Slots, dispatcher fallback, OpenAI wire format and the connection backend."""

import asyncio
import json

import httpx
import pytest

from localrouter.core.errors import BackendBusy, BackendRejected, BackendUnavailable
from localrouter.core.openai_wire import events_from_openai_sse, to_openai_body
from localrouter.core.records import Connection
from localrouter.core.types import (
    ChatRequest, Done, Message, ReasoningPart, TextDelta, TextPart, ToolCall, ToolCallPart, Usage, collect,
)
from localrouter.routing.connection import ConnectionBackend

ASK = {"messages": [{"role": "user", "content": "hi"}]}
REQUEST = ChatRequest(None, (Message("user", (TextPart("hi"),)),))


def _sse(*chunks, done=True):
    lines = [f"data: {json.dumps(chunk)}" for chunk in chunks] + (["data: [DONE]"] if done else [])

    async def stream():
        for line in lines:
            yield line

    async def read():
        return [event async for event in events_from_openai_sse(stream())]

    return asyncio.run(read())


def _delta(finish=None, **delta):
    return {"choices": [{"delta": delta, "finish_reason": finish}]}


def test_wire_joins_tool_fragments_even_without_an_id():
    events = _sse(
        _delta(tool_calls=[{"index": 0, "function": {"name": "f", "arguments": "{\"a\""}}]),
        _delta(tool_calls=[{"index": 0, "function": {"arguments": ":1}"}}]),
        _delta("stop"),
    )
    call, done = events
    assert (call.name, call.arguments, done) == ("f", '{"a":1}', Done("tool_calls", Usage()))
    assert call.id.startswith("call_")


@pytest.mark.parametrize("chunks, done", [((_delta(content="a"),), False), (({"error": {"message": "x"}},), True)])
def test_wire_rejects_a_cut_or_failed_stream(chunks, done):
    with pytest.raises(ValueError):
        _sse(*chunks, done=done)


def test_wire_does_not_send_old_reasoning_back():
    request = ChatRequest(None, (Message("assistant", (ReasoningPart("secret thought"), TextPart("ok"))),))
    assert to_openai_body(request, "m")["messages"] == [{"role": "assistant", "content": "ok"}]


def _connection(handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            backend = ConnectionBackend(client, Connection(1, "c", "http://x/v1", "tok"), "remote")
            return await collect(backend.chat(REQUEST))

    return asyncio.run(run())


def test_connection_calls_the_remote_model():
    def handler(request):
        assert str(request.url) == "http://x/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer tok"
        assert json.loads(request.content)["model"] == "remote"
        body = f"data: {json.dumps(_delta('stop', content='yo'))}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=body)

    assert _connection(handler).parts == (TextPart("yo"),)


@pytest.mark.parametrize("status, error", [(429, BackendBusy), (500, BackendUnavailable), (401, BackendRejected)])
def test_connection_maps_errors_without_leaking_the_token(status, error):
    with pytest.raises(error) as caught:
        _connection(lambda request: httpx.Response(status, text="bad key tok"))
    assert "tok" not in caught.value.message


def _chat(router, model="chat"):
    return router.client.post("/v1/chat/completions", json={**ASK, "model": model}, headers=router.auth)


def test_slot_names(router):
    assert _chat(router).status_code == 503  # empty slot
    assert router.fill_chat().status_code == 200
    assert _chat(router, "tiny").status_code == 200
    assert _chat(router, "other").status_code == 404
    assert _chat(router, "decision").status_code == 404  # a chat route only ever uses the chat slot


def _with_fallback(router):
    def remote(request):
        body = f"data: {json.dumps(_delta('stop', content='remote'))}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=body)

    router.services.dispatcher.client = httpx.AsyncClient(transport=httpx.MockTransport(remote))
    made = router.client.post("/admin/connections", json={"name": "far", "url": "http://far", "token": "t"},
                              headers=router.admin).json()
    assert made["has_token"] and "token" not in made
    router.fill_chat(({"kind": "local"}, {"kind": "connection", "connection_id": made["id"]}))
    return made


@pytest.mark.parametrize("events", [[BackendUnavailable("down")], []])
def test_fallback_to_the_next_backend(router, events):
    made = _with_fallback(router)
    router.engine.events = events
    response = _chat(router)
    assert response.headers["x-localrouter-backend"] == "connection:far"
    assert response.json()["choices"][0]["message"]["content"] == "remote"
    assert router.client.delete(f"/admin/connections/{made['id']}", headers=router.admin).status_code == 409


def test_no_fallback_when_the_backend_rejects(router):
    _with_fallback(router)
    router.engine.events = [BackendRejected(400, "no")]
    assert _chat(router).status_code == 400


def test_a_failed_load_keeps_the_slot_so_fallback_still_works(router):
    router.engine.load_error = BackendUnavailable("engine down")
    router.engine.events = [TextDelta("x"), Done("stop", Usage())]
    assert router.fill_chat().status_code == 502
    assert _chat(router).status_code == 200
    asyncio.run(router.services.slots.restore())
    assert "chat" in router.services.slots.snapshot()


def test_closing_the_stream_closes_the_backend(router):
    router.fill_chat()

    async def run():
        _, events = await router.services.dispatcher.chat(REQUEST)
        await events.__anext__()
        await events.aclose()
        return router.engine.closed

    assert asyncio.run(run()) == 1


def test_connection_only_slot_accepts_any_name(router):
    made = _with_fallback(router)
    body = {"model": "cloud", "backends": [{"kind": "connection", "connection_id": made["id"]}]}
    assert router.client.put("/admin/slots/chat", json=body, headers=router.admin).status_code == 200
    assert router.client.get("/v1/models", headers=router.auth).json()["data"][0]["id"] == "cloud"


def test_connections_must_be_local():
    from localrouter.core.local_url import is_local_url
    for url in ("http://far", "http://localhost:8080/v1", "http://10.0.0.5", "http://[::1]:11434",
                "http://host.docker.internal:11434", "https://box.local"):
        assert is_local_url(url), url
    for url in ("https://api.anthropic.com", "https://api.openai.com/v1", "http://8.8.8.8", "http://134744072",
                "http://localhost@api.openai.com", "ftp://box", "api.openai.com"):
        assert not is_local_url(url), url
