"""Ollama engine adapter."""

import asyncio
import json

import httpx
import pytest

from localrouter.core.errors import BackendBusy, BackendUnavailable, Invalid
from localrouter.core.records import Build, ModelEntry, Requirements
from localrouter.core.types import (
    ChatRequest, Done, ImagePart, Message, ReasoningDelta, ReasoningPart, TextDelta, TextPart,
    ToolCall, ToolCallPart, ToolDef, Usage,
)
from localrouter.engines.ollama import OllamaEngine
from localrouter.progress import Progress

ENTRY = ModelEntry("m", "M", "chat", "o/r", frozenset(), (Build("q", 1, "", {"ollama": {}}, Requirements()),))
ASK = ChatRequest(None, (Message("user", (TextPart("hi"),)),))


def _run(handler, action):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await action(OllamaEngine(client, lambda: "http://ollama"))

    return asyncio.run(run())


def _chat(handler, request=ASK):
    async def action(engine):
        return [event async for event in engine.backend(ENTRY, "q").chat(request)]

    return _run(handler, action)


def _lines(*pieces):
    return httpx.Response(200, text="".join(json.dumps(piece) + "\n" for piece in pieces))


def _call(name):
    return {"message": {"tool_calls": [{"function": {"name": name, "arguments": {"a": 1}}}]}}


def test_stream_thinking_tools_and_last_chunk():
    events = _chat(lambda request: _lines(
        {"message": {"content": "<thi"}}, {"message": {"content": "nk>t</think>a"}},
        _call("f"), _call("g"),
        {"message": {"content": "!"}, "done": True, "eval_count": 2, "prompt_eval_count": 5},
    ))
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    thinking = "".join(e.text for e in events if isinstance(e, ReasoningDelta))
    calls = [e for e in events if isinstance(e, ToolCall)]
    assert (text, thinking) == ("a!", "t")
    assert [c.arguments for c in calls] == ['{"a": 1}'] * 2 and calls[0].id != calls[1].id
    assert events[-1] == Done("tool_calls", Usage(5, 2))


def test_request_body():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return _lines({"done": True})

    _chat(handler, ChatRequest(None, (
        Message("assistant", (ReasoningPart("old"), ToolCallPart("1", "f", '{"a":1}'))),
    ), system="s", tools=(ToolDef("f", "", {}),), tool_choice="none", max_tokens=5))
    assert seen["messages"] == [{"role": "system", "content": "s"},
                                {"role": "assistant", "tool_calls": [{"function": {"name": "f", "arguments": {"a": 1}}}]}]
    assert "tools" not in seen and seen["options"] == {"num_predict": 5} and seen["model"] == "hf.co/o/r:q"


@pytest.mark.parametrize("response, error", [
    (httpx.Response(404, json={"error": "model not found"}), BackendUnavailable),  # lets a fallback answer
    (httpx.Response(503), BackendBusy),
    (_lines({"message": {"content": "cut"}}), BackendUnavailable),
])
def test_failures(response, error):
    with pytest.raises(error):
        _chat(lambda request: response)


def test_image_url_is_refused():
    with pytest.raises(Invalid):
        _chat(lambda request: _lines({"done": True}),
              ChatRequest(None, (Message("user", (ImagePart("", url="http://x/a.png"),)),)))


def test_downloaded_and_pull():
    progress = Progress()

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "laya:latest"}]})
        return _lines({"status": "pulling", "total": 10, "completed": 4}, {"status": "success"})

    assert _run(handler, lambda engine: engine.downloaded()) == {"laya", "laya:latest"}
    _run(handler, lambda engine: engine.download(ENTRY, "q", progress))
    assert progress.snapshot()["done"] == 4 and not progress.snapshot()["active"]
