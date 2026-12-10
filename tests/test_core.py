"""Shared contracts and app wiring."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from localrouter.app import create_app
from localrouter.config import Config
from localrouter.core.errors import AllBackendsFailed, BackendBusy, BackendUnavailable, Invalid
from localrouter.core.records import Build, ModelEntry, Requirements
from localrouter.core.types import (
    ChatRequest, Done, Message, ReasoningDelta, ReasoningPart, TextDelta, TextPart,
    ToolCall, ToolCallPart, ToolDef, Usage, collect, estimate_tokens,
)


def _collect(*events):
    async def stream():
        for event in events:
            yield event

    return asyncio.run(collect(stream()))


def test_collect_joins_deltas_and_keeps_order():
    result = _collect(
        ReasoningDelta("th"), ReasoningDelta("ink"), TextDelta("a"), TextDelta("b"),
        ToolCall("1", "f", "{}"), TextDelta("c"), Done("tool_calls", Usage(3, 4)),
    )
    assert result.parts == (ReasoningPart("think"), TextPart("ab"), ToolCallPart("1", "f", "{}"), TextPart("c"))
    assert (result.finish, result.usage) == ("tool_calls", Usage(3, 4))


@pytest.mark.parametrize("events", [(TextDelta("a"),), (Done("stop", Usage()), TextDelta("late"))])
def test_collect_rejects_a_broken_stream(events):
    with pytest.raises(BackendUnavailable):
        _collect(*events)


def test_estimate_tokens_counts_system_messages_and_tools():
    request = ChatRequest(None, (Message("user", (TextPart("abcd"),)),), system="abcd",
                          tools=(ToolDef("ab", "cd", {}),))
    assert estimate_tokens(request) == 4  # 4 + 4 + (2 + 2 + len("{}")) = 14 characters, rounded up


def test_model_source_per_engine():
    build = Build("q4", 1, "", {"ollama": {}, "llamacpp": {"ref": "m.gguf"}}, Requirements())
    named = Build("lib", 1, "", {"ollama": {"model": "laya:latest"}}, Requirements())
    entry = ModelEntry("m", "M", "chat", "org/repo", frozenset(), (build, named))
    assert entry.source("q4", "ollama") == "hf.co/org/repo:q4"
    assert entry.source("q4", "llamacpp") == "org/repo/m.gguf"
    assert entry.source("lib", "ollama") == "laya:latest"
    with pytest.raises(KeyError):
        entry.build("missing")


def test_error_statuses():
    assert (BackendBusy("x").status, BackendBusy("x").retryable) == (503, True)
    assert AllBackendsFailed("x").status == 502
    assert AllBackendsFailed("x", all_busy=True).status == 503


def test_app_starts_and_shapes_errors_by_path(tmp_path):
    app = create_app(Config(data_dir=tmp_path, web_dir=tmp_path / "none"), engines={})
    paths = ("/v1/chat/completions", "/v1/responses", "/v1/messages", "/admin/x")

    def fail():
        raise Invalid("bad")

    for path in paths:
        app.add_api_route(path, fail, methods=["GET"])

    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        bodies = {path: client.get(path).json() for path in paths}
        assert app.state.services.config.models_dir.is_dir()

    openai = {"error": {"message": "bad", "type": "invalid_request_error", "code": "invalid_request"}}
    assert bodies["/v1/chat/completions"] == openai
    assert bodies["/v1/responses"] == openai
    assert bodies["/v1/messages"] == {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    assert bodies["/admin/x"] == {"detail": "bad", "code": "invalid_request"}
