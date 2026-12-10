"""POST /v1/responses."""

import json

from localrouter.core.errors import BackendUnavailable
from localrouter.core.types import Done, TextDelta, TextPart, ToolCall, ToolCallPart, Usage

TOOL = {"type": "function", "name": "f", "parameters": {"type": "object"}}


def _post(router, **body):
    router.fill_chat()
    body.setdefault("input", "hi")
    return router.client.post("/v1/responses", json=body, headers=router.auth)


def _events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_input_items(router):
    _post(router, instructions="sys", tools=[TOOL, {"type": "web_search"}], input=[
        {"role": "user", "content": "no type field"},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "calling"}]},
        {"type": "function_call", "call_id": "1", "name": "f", "arguments": "{}"},
        {"type": "function_call", "call_id": "2", "name": "f", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "1", "output": "a"},
    ])
    request = router.engine.requests[0]
    assert request.system == "sys" and [tool.name for tool in request.tools] == ["f"]
    assert [message.role for message in request.messages] == ["user", "assistant", "tool"]
    assert request.messages[1].parts == (TextPart("calling"), ToolCallPart("1", "f", "{}"), ToolCallPart("2", "f", "{}"))


def test_previous_response_id_is_refused(router):
    assert _post(router, previous_response_id="r").status_code == 422


def test_stream_events_are_ordered(router):
    router.engine.events = [TextDelta("a"), ToolCall("1", "f", "{}"), Done("tool_calls", Usage(1, 2))]
    events = _events(_post(router, stream=True, tools=[TOOL]))
    assert [event["type"] for event in events] == [
        "response.created", "response.output_item.added", "response.content_part.added",
        "response.output_text.delta", "response.output_text.done", "response.content_part.done",
        "response.output_item.done", "response.output_item.added", "response.function_call_arguments.delta",
        "response.function_call_arguments.done", "response.output_item.done", "response.completed"]
    assert [event["sequence_number"] for event in events] == list(range(len(events)))
    assert [item["type"] for item in events[-1]["response"]["output"]] == ["message", "function_call"]


def test_plain_reply_and_failed_stream(router):
    assert _post(router).json()["output"][0]["content"][0]["text"] == "hi"
    router.engine.events = [TextDelta("a"), BackendUnavailable("cut")]
    assert _events(_post(router, stream=True))[-1]["type"] == "response.failed"
