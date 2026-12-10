"""OpenAI Responses router: POST /v1/responses for Codex CLI."""

import json
import time
from collections.abc import AsyncIterator
from contextlib import suppress
from secrets import token_hex

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ..auth import require_token
from ..core.errors import Invalid, RouterError
from ..core.types import (
    ChatRequest, Done, ImagePart, Message, Part, ReasoningDelta, ReasoningPart,
    TextDelta, TextPart, ToolCall, ToolCallPart, ToolDef, ToolResultPart, Usage,
    collect,
)
from .chat_completions import error_body

router = APIRouter()

_MESSAGE_ROLES = ("user", "assistant", "system", "developer")
_TEXT_KINDS = ("input_text", "output_text")


def _item_id(prefix: str) -> str:
    return f"{prefix}_{token_hex(12)}"


def _response(
    resp_id: str, created_at: int, model: str, request: ChatRequest,
    kept_tools: list[dict], status: str, output: list[dict], usage: dict | None,
) -> dict:
    return {
        "id": resp_id,
        "object": "response",
        "created_at": created_at,
        "status": status,
        "error": None,
        "incomplete_details": None,
        "instructions": request.system or None,
        "model": model,
        "output": output,
        "parallel_tool_calls": True,
        "previous_response_id": None,
        "reasoning": None,
        "store": False,
        "temperature": request.temperature,
        "tool_choice": request.tool_choice,
        "tools": kept_tools,
        "top_p": request.top_p,
        "max_output_tokens": request.max_tokens,
        "usage": usage,
        "metadata": {},
    }


def _usage(usage: Usage) -> dict:
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "total_tokens": usage.input_tokens + usage.output_tokens,
    }


def _image_part(image_url: str) -> ImagePart:
    if image_url.startswith("data:"):
        header, _, data = image_url.partition(",")
        media_type = header[5:].split(";", 1)[0] or "application/octet-stream"
        return ImagePart(media_type=media_type, data=data)
    # URL images are never fetched here; engines that need bytes raise Invalid.
    return ImagePart(url=image_url)


def _parse_content(content: object) -> list[Part]:
    if isinstance(content, str):
        return [TextPart(content)]
    if not isinstance(content, list):
        raise Invalid("message content must be a string or a list of parts")
    parts: list[Part] = []
    for entry in content:
        if not isinstance(entry, dict):
            raise Invalid("content parts must be JSON objects")
        kind = entry.get("type")
        if kind in _TEXT_KINDS:
            text = entry.get("text")
            if not isinstance(text, str):
                raise Invalid("text content parts require string text")
            parts.append(TextPart(text))
        elif kind == "input_image":
            image_url = entry.get("image_url")
            if not isinstance(image_url, str) or not image_url:
                raise Invalid("input_image parts require image_url")
            parts.append(_image_part(image_url))
        # refusal and unknown part types are dropped
    return parts


def _parse_input(raw: object) -> tuple[list[Message], list[str]]:
    if isinstance(raw, str):
        return ([Message("user", (TextPart(raw),))] if raw else []), []
    if not isinstance(raw, list):
        raise Invalid("input must be a string or a list of items")

    messages: list[Message] = []
    system: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            raise Invalid("input items must be JSON objects")
        kind = item.get("type") or ("message" if "role" in item else None)
        if kind == "message":
            role = item.get("role")
            if role not in _MESSAGE_ROLES:
                raise Invalid(f"unsupported message role: {role!r}")
            parts = _parse_content(item.get("content"))
            if role in ("system", "developer"):
                for part in parts:
                    if not isinstance(part, TextPart):
                        raise Invalid("system messages support text only")
                    system.append(part.text)
            else:
                messages.append(Message(role, tuple(parts)))
        elif kind == "function_call":
            call_id = item.get("call_id") or item.get("id")
            name = item.get("name")
            arguments = item.get("arguments")
            if not isinstance(call_id, str) or not call_id:
                raise Invalid("function_call items require call_id")
            if not isinstance(name, str) or not name:
                raise Invalid("function_call items require name")
            if arguments is None:
                arguments = "{}"
            if not isinstance(arguments, str):
                raise Invalid("function_call arguments must be a string")
            messages.append(Message("assistant", (ToolCallPart(call_id, name, arguments),)))
        elif kind == "function_call_output":
            call_id = item.get("call_id")
            output = item.get("output", "")
            if not isinstance(call_id, str) or not call_id:
                raise Invalid("function_call_output items require call_id")
            if isinstance(output, dict | list):
                content = json.dumps(output, ensure_ascii=False)
            elif isinstance(output, str):
                content = output
            else:
                raise Invalid("function_call_output output must be a string or an object")
            messages.append(Message("tool", (ToolResultPart(call_id, content),)))
        # reasoning items cannot be reconstructed and are dropped

    # One assistant turn arrives as several items; chat templates need it as one message.
    merged: list[Message] = []
    for message in messages:
        if merged and message.role == "assistant" == merged[-1].role:
            merged[-1] = Message("assistant", merged[-1].parts + message.parts)
        else:
            merged.append(message)
    return merged, system


def _parse_tools(raw: object) -> tuple[list[ToolDef], list[dict]]:
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        raise Invalid("tools must be a list")
    tools: list[ToolDef] = []
    kept: list[dict] = []
    for tool in raw:
        if not isinstance(tool, dict) or tool.get("type") != "function":
            continue  # non-function tool types are dropped silently
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            raise Invalid("function tools require a name")
        description = tool.get("description", "")
        parameters = tool.get("parameters", {})
        tools.append(ToolDef(
            name,
            description if isinstance(description, str) else "",
            parameters if isinstance(parameters, dict) else {},
        ))
        kept.append(tool)
    return tools, kept


def _parse_tool_choice(raw: object) -> str:
    if raw is None:
        return "auto"
    if isinstance(raw, str):
        if raw in ("auto", "none", "required"):
            return raw
        raise Invalid(f"unsupported tool_choice: {raw!r}")
    if isinstance(raw, dict) and raw.get("type") == "function":
        name = raw.get("name")
        if isinstance(name, str) and name:
            return name
    raise Invalid("tool_choice must be auto, none, required or a function object")


def _optional_number(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise Invalid(f"{field} must be a number")
    return float(value)


async def _parse_request(request: Request) -> tuple[ChatRequest, list[dict]]:
    try:
        body = await request.json()
    except Exception:
        raise Invalid("Request body must be valid JSON") from None
    if not isinstance(body, dict):
        raise Invalid("Request body must be a JSON object")

    if body.get("previous_response_id") is not None:
        raise Invalid("previous_response_id is not supported: /v1/responses is stateless")

    model = body.get("model")
    if model is not None and not isinstance(model, str):
        raise Invalid("model must be a string")

    system_parts: list[str] = []
    instructions = body.get("instructions")
    if instructions is not None:
        if not isinstance(instructions, str):
            raise Invalid("instructions must be a string")
        if instructions:
            system_parts.append(instructions)

    messages, input_system = _parse_input(body.get("input"))
    system_parts.extend(input_system)

    tools, kept_tools = _parse_tools(body.get("tools"))
    stream = body.get("stream", False)
    if not isinstance(stream, bool):
        raise Invalid("stream must be a boolean")
    max_tokens = body.get("max_output_tokens")
    if max_tokens is not None and (
        isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1
    ):
        raise Invalid("max_output_tokens must be a positive integer")

    chat_request = ChatRequest(
        model=model,
        messages=tuple(messages),
        system="\n".join(system_parts),
        tools=tuple(tools),
        tool_choice=_parse_tool_choice(body.get("tool_choice")),
        temperature=_optional_number(body.get("temperature"), "temperature"),
        top_p=_optional_number(body.get("top_p"), "top_p"),
        max_tokens=max_tokens,
        stream=stream,
    )
    return chat_request, kept_tools


def _output_items(parts: tuple[Part, ...]) -> list[dict]:
    items: list[dict] = []
    for part in parts:
        if isinstance(part, ReasoningPart):
            items.append({
                "type": "reasoning", "id": _item_id("rs"), "summary": [],
                "content": [{"type": "reasoning_text", "text": part.text}],
            })
        elif isinstance(part, TextPart):
            items.append({
                "type": "message", "id": _item_id("msg"), "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": part.text, "annotations": []}],
            })
        elif isinstance(part, ToolCallPart):
            items.append({
                "type": "function_call", "id": _item_id("fc"), "call_id": part.id,
                "name": part.name, "arguments": part.arguments, "status": "completed",
            })
    return items


async def _stream_events(
    events: AsyncIterator, chat_request: ChatRequest, kept_tools: list[dict],
) -> AsyncIterator[str]:
    resp_id = _item_id("resp")
    created_at = int(time.time())
    model = chat_request.model or "chat"
    seq = 0
    output: list[dict] = []

    def _event(event_type: str, **fields: object) -> dict:
        nonlocal seq
        event = {"type": event_type, "sequence_number": seq, **fields}
        seq += 1
        return event

    def _sse(event: dict) -> str:
        return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

    def response_body(status: str, output_items: list[dict], usage: dict | None) -> dict:
        return _response(resp_id, created_at, model, chat_request, kept_tools, status, output_items, usage)

    def close_message(output_index: int) -> list[str]:
        nonlocal message_item
        text = "".join(text_chunks)
        text_chunks.clear()
        item = message_item
        message_item = None
        item_id = item["id"]
        part = {"type": "output_text", "text": text, "annotations": []}
        chunks = [
            _sse(_event("response.output_text.done", item_id=item_id,
                        output_index=output_index, content_index=0, text=text, logprobs=[])),
            _sse(_event("response.content_part.done", item_id=item_id,
                        output_index=output_index, content_index=0, part=part)),
        ]
        item["content"] = [part]
        item["status"] = "completed"
        chunks.append(_sse(_event("response.output_item.done", output_index=output_index, item=item)))
        output.append(item)
        return chunks

    message_item: dict | None = None
    text_chunks: list[str] = []
    output_index = 0

    try:
        yield _sse(_event("response.created", response=response_body("in_progress", [], None)))

        async for event in events:
            if isinstance(event, ReasoningDelta):
                continue  # the Responses event set has no reasoning delta event
            if isinstance(event, TextDelta):
                if message_item is None:
                    message_item = {"type": "message", "id": _item_id("msg"),
                                    "status": "in_progress", "role": "assistant", "content": []}
                    yield _sse(_event("response.output_item.added", output_index=output_index, item=message_item))
                    yield _sse(_event("response.content_part.added", item_id=message_item["id"],
                                      output_index=output_index, content_index=0,
                                      part={"type": "output_text", "text": "", "annotations": []}))
                text_chunks.append(event.text)
                yield _sse(_event("response.output_text.delta", item_id=message_item["id"],
                                  output_index=output_index, content_index=0,
                                  delta=event.text, logprobs=[]))
            elif isinstance(event, ToolCall):
                if message_item is not None:
                    for chunk in close_message(output_index):
                        yield chunk
                    output_index += 1
                call_item = {"type": "function_call", "id": _item_id("fc"), "call_id": event.id,
                             "name": event.name, "arguments": "", "status": "in_progress"}
                yield _sse(_event("response.output_item.added", output_index=output_index, item=call_item))
                yield _sse(_event("response.function_call_arguments.delta", item_id=call_item["id"],
                                  output_index=output_index, delta=event.arguments))
                done_item = dict(call_item, arguments=event.arguments, status="completed")
                yield _sse(_event("response.function_call_arguments.done", item_id=call_item["id"],
                                  output_index=output_index, arguments=event.arguments))
                yield _sse(_event("response.output_item.done", output_index=output_index, item=done_item))
                output.append(done_item)
                output_index += 1
            elif isinstance(event, Done):
                if message_item is not None:
                    for chunk in close_message(output_index):
                        yield chunk
                status = "incomplete" if event.finish == "length" else "completed"
                final = response_body(status, output, _usage(event.usage))
                if status == "incomplete":
                    final["incomplete_details"] = {"reason": "max_output_tokens"}
                yield _sse(_event("response.completed", response=final))
                return

        failed = response_body("failed", output, None)
        failed["error"] = {"code": "backend_unavailable",
                           "message": "Backend stream ended without a completion event"}
        yield _sse(_event("response.failed", response=failed))
    except RouterError as error:
        failed = response_body("failed", output, None)
        failed["error"] = error_body(error)["error"]
        yield _sse(_event("response.failed", response=failed))
    finally:
        with suppress(Exception):
            await events.aclose()


@router.post("/v1/responses")
async def create_response(request: Request, _token=Depends(require_token)) -> Response:
    services = request.app.state.services
    chat_request, kept_tools = await _parse_request(request)
    label, events = await services.dispatcher.chat(chat_request)

    if chat_request.stream:
        return StreamingResponse(
            _stream_events(events, chat_request, kept_tools),
            media_type="text/event-stream",
            headers={"X-LocalRouter-Backend": label, "Cache-Control": "no-cache"},
        )

    try:
        result = await collect(events)
    finally:
        with suppress(Exception):
            await events.aclose()

    status = "incomplete" if result.finish == "length" else "completed"
    body = _response(
        _item_id("resp"), int(time.time()), chat_request.model or "chat", chat_request,
        kept_tools, status, _output_items(result.parts), _usage(result.usage),
    )
    if status == "incomplete":
        body["incomplete_details"] = {"reason": "max_output_tokens"}
    return JSONResponse(body, headers={"X-LocalRouter-Backend": label})
