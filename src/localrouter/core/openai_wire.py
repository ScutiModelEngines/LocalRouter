"""Translation between ChatRequest/ChatEvent and the OpenAI chat wire format.

Used by both the connection backend (talking to a remote OpenAI-compatible
server) and the chat completions adapter (talking to the caller). Engines only
see the internal form; remote OpenAI-style connections only see this one.
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from .types import (
    ChatEvent,
    ChatRequest,
    Done,
    ImagePart,
    Message,
    Part,
    ReasoningDelta,
    ReasoningPart,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolResultPart,
    Usage,
)


def _content_part(part: Part) -> dict[str, Any]:
    if isinstance(part, (TextPart, ReasoningPart)):
        return {"type": "text", "text": part.text}
    if isinstance(part, ImagePart):
        if part.data:
            url = f"data:{part.media_type};base64,{part.data}"
        elif part.url:
            url = part.url
        else:
            raise ValueError("image part has neither data nor url")
        return {"type": "image_url", "image_url": {"url": url}}
    raise ValueError(f"{type(part).__name__} is not a content part")


def _message_bodies(message: Message) -> list[dict[str, Any]]:
    """One internal message to one or more OpenAI messages (tool results split off)."""
    # Earlier reasoning is not sent back: a server would read it as part of the answer.
    texts = [part.text for part in message.parts if isinstance(part, TextPart)]
    images = [part for part in message.parts if isinstance(part, ImagePart)]
    calls = [part for part in message.parts if isinstance(part, ToolCallPart)]
    results = [part for part in message.parts if isinstance(part, ToolResultPart)]

    bodies: list[dict[str, Any]] = [
        {"role": "tool", "tool_call_id": result.tool_call_id, "content": result.content}
        for result in results
    ]

    rest: list[dict[str, Any]] = []
    if calls:
        rest.append({"role": message.role, "content": "\n".join(texts) if texts else None,
                     "tool_calls": [
                         {"id": call.id, "type": "function",
                          "function": {"name": call.name, "arguments": call.arguments}}
                         for call in calls
                     ]})
        texts = []
    if images or texts:
        if images:
            content: list[dict[str, Any]] = [{"type": "text", "text": text} for text in texts]
            content += [_content_part(image) for image in images]
            rest.append({"role": message.role, "content": content})
        else:
            rest.append({"role": message.role, "content": "\n".join(texts)})
    bodies.extend(rest)
    return bodies


def to_openai_body(request: ChatRequest, model: str) -> dict[str, Any]:
    """Internal request to an OpenAI chat body. Always streams, always asks for usage."""
    messages: list[dict[str, Any]] = []
    if request.system:
        messages.append({"role": "system", "content": request.system})
    for message in request.messages:
        messages.extend(_message_bodies(message))

    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    if request.tools:
        body["tools"] = [
            {"type": "function",
             "function": {"name": tool.name, "description": tool.description,
                          "parameters": tool.parameters}}
            for tool in request.tools
        ]
        if request.tool_choice != "auto":
            body["tool_choice"] = (request.tool_choice
                                   if request.tool_choice in ("none", "required")
                                   else {"type": "function", "function": {"name": request.tool_choice}})

    for key, value in (("temperature", request.temperature), ("top_p", request.top_p),
                       ("max_tokens", request.max_tokens)):
        if value is not None:
            body[key] = value
    if request.stop:
        body["stop"] = list(request.stop)
    return body


_FINISH = {"tool_calls": "tool_calls", "length": "length", "function_call": "tool_calls"}


def _new_call_id() -> str:
    return f"call_{uuid.uuid4().hex[:12]}"  # unique across turns: results are matched by id


class _Fragments:
    """OpenAI streams tool calls as fragments keyed by index. Accumulate, emit complete calls only."""

    def __init__(self) -> None:
        self.calls: dict[int, list[str]] = {}   # index -> [id, name, arguments]
        self.emitted: set[int] = set()

    def feed(self, fragments: list[dict[str, Any]]) -> list[ToolCall]:
        for fragment in fragments:
            index = fragment.get("index", 0)
            slot = self.calls.setdefault(index, ["", "", ""])
            function = fragment.get("function") or {}
            if fragment.get("id"):
                slot[0] = fragment["id"]
            if function.get("name"):
                slot[1] = function["name"]
            if function.get("arguments"):
                slot[2] += function["arguments"]
        return self._complete()

    def _complete(self) -> list[ToolCall]:
        """A call is complete when a later index has started; the rest wait for the end."""
        events: list[ToolCall] = []
        if not self.calls:
            return events
        last = max(self.calls)
        for index in sorted(self.calls):
            if index in self.emitted or index >= last:
                continue
            call_id, name, arguments = self.calls[index]
            if not name:
                continue
            self.emitted.add(index)
            events.append(ToolCall(call_id or _new_call_id(), name, arguments))
        return events

    def flush(self) -> list[ToolCall]:
        """Every accumulated call, in index order, once each."""
        events: list[ToolCall] = []
        for index in sorted(self.calls):
            if index in self.emitted:
                continue
            call_id, name, arguments = self.calls[index]
            if not name:
                continue
            self.emitted.add(index)
            events.append(ToolCall(call_id or _new_call_id(), name, arguments))
        return events


async def events_from_openai_sse(lines: AsyncIterator[str]) -> AsyncIterator[ChatEvent]:
    """OpenAI SSE lines to internal events. Joins tool call fragments into complete ToolCalls."""
    fragments = _Fragments()
    usage = Usage()
    finish = "stop"
    completed = False
    async for line in lines:
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            completed = True
            break
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError as error:
            raise ValueError(f"SSE chunk is not JSON: {error}") from error

        if chunk.get("error"):
            raise ValueError("the server reported an error in the stream")
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                yield TextDelta(delta["content"])
            if delta.get("reasoning_content"):
                yield ReasoningDelta(delta["reasoning_content"])
            for call in fragments.feed(delta.get("tool_calls") or []):
                yield call
            if choice.get("finish_reason") is not None:
                finish = _FINISH.get(choice["finish_reason"], "stop")
                completed = True
        if chunk.get("usage"):
            reported = chunk["usage"]
            usage = Usage(reported.get("prompt_tokens") or 0, reported.get("completion_tokens") or 0)

    if not completed:
        raise ValueError("the stream ended early")
    for call in fragments.flush():
        yield call
    if fragments.emitted and finish == "stop":
        finish = "tool_calls"
    yield Done(finish, usage)
