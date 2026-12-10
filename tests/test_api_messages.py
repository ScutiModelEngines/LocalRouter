"""POST /v1/messages and count_tokens."""

import json

import pytest

from localrouter.core.types import Done, ReasoningDelta, TextDelta, ToolCall, ToolResultPart, TextPart, Usage

TOOL = {"name": "f", "input_schema": {"type": "object"}}


def _post(router, path="/v1/messages", **body):
    router.fill_chat()
    body.setdefault("messages", [{"role": "user", "content": "hi"}])
    return router.client.post(path, json=body, headers={"x-api-key": router.auth["Authorization"][7:]})


def test_request_translation(router):
    _post(router, system=[{"type": "text", "text": "sys"}], tool_choice={"type": "any"},
          tools=[TOOL, {"type": "web_search_20250305", "name": "web_search"}],
          messages=[{"role": "user", "content": [
              {"type": "tool_result", "tool_use_id": "1", "content": "42"}, {"type": "text", "text": "go on"}]}])
    request = router.engine.requests[0]
    assert (request.system, request.tool_choice, [tool.name for tool in request.tools]) == ("sys", "required", ["f"])
    assert request.messages[0].parts == (ToolResultPart("1", "42"),)
    assert request.messages[1].parts == (TextPart("go on"),)


def test_stream_every_event_carries_its_type(router):
    router.engine.events = [ReasoningDelta("t"), TextDelta("a"), ToolCall("1", "f", "{}"), Done("tool_calls", Usage(7, 2))]
    lines = _post(router, stream=True, tools=[TOOL]).text.splitlines()
    names = [line[7:] for line in lines if line.startswith("event: ")]
    data = [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
    assert [item["type"] for item in data] == names
    assert names[0] == "message_start" and names[-2:] == ["message_delta", "message_stop"]
    assert [item["index"] for item in data if item["type"] == "content_block_start"] == [0, 1, 2]
    assert data[-2]["delta"]["stop_reason"] == "tool_use"
    assert data[-2]["usage"] == {"input_tokens": 7, "output_tokens": 2}


def test_plain_reply(router):
    router.engine.events = [ReasoningDelta("t"), TextDelta("a"), Done("length", Usage(7, 2))]
    body = _post(router).json()
    assert body["content"] == [{"type": "thinking", "thinking": "t", "signature": ""}, {"type": "text", "text": "a"}]
    assert (body["stop_reason"], body["usage"]["input_tokens"]) == ("max_tokens", 7)


def test_count_tokens(router):
    assert _post(router, "/v1/messages/count_tokens").json() == {"input_tokens": 1}


@pytest.mark.parametrize("messages", [None, "hi", []])
def test_bad_messages_are_422(router, messages):
    response = _post(router, messages=messages)
    assert response.status_code == 422 and response.json()["type"] == "error"
