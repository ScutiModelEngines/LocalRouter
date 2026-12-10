"""POST /v1/chat/completions."""

import json

import pytest

from localrouter.core.errors import BackendUnavailable
from localrouter.core.types import Done, ReasoningDelta, TextDelta, TextPart, ToolCall, ToolCallPart, ToolResultPart, Usage

TOOL = {"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}


def _post(router, **body):
    router.fill_chat()
    body.setdefault("messages", [{"role": "user", "content": "hi"}])
    return router.client.post("/v1/chat/completions", json=body, headers=router.auth)


def _data(response):
    return [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]


def test_request_translation(router):
    _post(router, tools=[TOOL], tool_choice={"type": "function", "function": {"name": "f"}}, messages=[
        {"role": "system", "content": "be short"},
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "1", "content": [{"type": "text", "text": "42"}]},
    ])
    request = router.engine.requests[0]
    assert (request.system, request.tool_choice) == ("be short", "f")
    assert request.messages[0].parts == (ToolCallPart("1", "f", "{}"),)
    assert request.messages[1].parts == (ToolResultPart("1", "42"),)


@pytest.mark.parametrize("messages", [None, [], "hi", [{"role": "robot", "content": "x"}]])
def test_bad_messages_are_422(router, messages):
    response = _post(router, messages=messages)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"


def test_reply_with_tool_call(router):
    router.engine.events = [ReasoningDelta("t"), ToolCall("1", "f", "{}"), Done("tool_calls", Usage(2, 3))]
    body = _post(router, tools=[TOOL]).json()
    message = body["choices"][0]["message"]
    assert message["content"] is None and message["reasoning_content"] == "t"
    assert message["tool_calls"][0]["function"] == {"name": "f", "arguments": "{}"}
    assert (body["choices"][0]["finish_reason"], body["usage"]["total_tokens"]) == ("tool_calls", 5)


def test_stream_and_mid_stream_error(router):
    router.engine.events = [TextDelta("a"), Done("stop", Usage(1, 1))]
    data = _data(_post(router, stream=True))
    assert data[-1] == "[DONE]" and json.loads(data[-2])["choices"][0]["finish_reason"] == "stop"
    router.engine.events = [TextDelta("a"), BackendUnavailable("cut")]
    data = _data(_post(router, stream=True))
    assert json.loads(data[-2])["error"]["code"] == "backend_unavailable"
