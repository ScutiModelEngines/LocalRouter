"""Anthropic Messages router."""

import asyncio
import dataclasses
import json
import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..auth import require_token
from ..core.errors import Invalid, RouterError
from ..core.types import (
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
    ToolDef,
    ToolResultPart,
    collect,
    estimate_tokens,
)

router = APIRouter()
_log = logging.getLogger("uvicorn.error")

_ERROR_TYPES = {
    401: "authentication_error",
    402: "billing_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    529: "overloaded_error",
}


def error_body(error: RouterError) -> dict:
    default = "api_error" if error.status >= 500 else "invalid_request_error"
    error_type = _ERROR_TYPES.get(error.status, default)
    if error.code == "backend_busy":
        error_type = "overloaded_error"
    return {"type": "error", "error": {"type": error_type, "message": error.message}}


def _stop_reason(finish: str) -> str:
    return {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}[finish]


def _error_type(error: RouterError) -> str:
    default = "api_error" if error.status >= 500 else "invalid_request_error"
    error_type = _ERROR_TYPES.get(error.status, default)
    if error.code == "backend_busy":
        error_type = "overloaded_error"
    return error_type


def _sse(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps({'type': event_type, **data})}\n\n"


def _parse_system(system) -> str:
    if isinstance(system, str):
        return system
    if isinstance(system, list):
        return "".join(
            block.get("text", "")
            for block in system
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def _parse_content_blocks(content) -> list:
    parts = []
    if isinstance(content, str):
        return [TextPart(content)]
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                parts.append(TextPart(block.get("text", "")))
            elif btype == "image":
                source = block.get("source") or {}
                stype = source.get("type")
                if stype == "base64":
                    parts.append(ImagePart(source.get("media_type", ""), source.get("data", "")))
                else:
                    # The router never fetches image URLs; engines that need bytes raise Invalid for them.
                    parts.append(ImagePart(source.get("media_type", ""), url=str(source.get("url", ""))))
            elif btype == "tool_use":
                parts.append(ToolCallPart(block.get("id", ""), block.get("name", ""), json.dumps(block.get("input", {}))))
            elif btype == "tool_result":
                content = block.get("content", "")
                if isinstance(content, list):
                    texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
                    content = "".join(texts) if texts else json.dumps(content)
                elif not isinstance(content, str):
                    content = json.dumps(content)
                parts.append(ToolResultPart(block.get("tool_use_id", ""), content, bool(block.get("is_error", False))))
            elif btype == "thinking":
                parts.append(ReasoningPart(block.get("thinking", "")))
    return parts


def _parse_messages(messages) -> list:
    result = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role", "user")
        parts = _parse_content_blocks(message.get("content", ""))
        if role == "user":
            tool_results = [p for p in parts if isinstance(p, ToolResultPart)]
            rest = [p for p in parts if not isinstance(p, ToolResultPart)]
            if tool_results:
                result.append(Message("tool", tuple(tool_results)))
            if rest:
                result.append(Message("user", tuple(rest)))
        elif role in ("assistant", "tool"):
            result.append(Message(role, tuple(parts)))
        else:
            # Unknown roles (e.g. system) are not used by Anthropic messages; treat as user.
            result.append(Message("user", tuple(parts)))
    return result


def _parse_tools(tools) -> list:
    result = []
    for tool in tools or []:
        if not isinstance(tool, dict) or tool.get("type") not in (None, "custom"):
            continue  # Anthropic's own server tools cannot run on a local model
        result.append(ToolDef(tool.get("name", ""), tool.get("description", ""), tool.get("input_schema", {})))
    return result


def _parse_tool_choice(tool_choice) -> str:
    if tool_choice == "auto" or tool_choice == "none":
        return tool_choice
    if isinstance(tool_choice, dict):
        ttype = tool_choice.get("type")
        if ttype == "auto":
            return "auto"
        if ttype == "none":
            return "none"
        if ttype in ("required", "any"):
            return "required"
        if ttype == "tool":
            return tool_choice.get("name", "auto")
    return "auto"


async def _read_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception as exc:
        raise Invalid("Invalid JSON body") from exc
    if not isinstance(body, dict):
        raise Invalid("Request body must be a JSON object")
    if not isinstance(body.get("messages"), list) or not body["messages"]:
        raise Invalid("messages must be a non-empty list")
    return body


def _parse_request(body: dict) -> ChatRequest:
    model = body.get("model")
    system = _parse_system(body.get("system", ""))
    messages = tuple(_parse_messages(body.get("messages", [])))
    tools = tuple(_parse_tools(body.get("tools")))
    tool_choice = _parse_tool_choice(body.get("tool_choice", "auto"))
    temperature = body.get("temperature")
    top_p = body.get("top_p")
    max_tokens = body.get("max_tokens")
    stop = tuple(body.get("stop_sequences") or [])
    stream = bool(body.get("stream", False))
    return ChatRequest(
        model=model,
        messages=messages,
        system=system,
        tools=tools,
        tool_choice=tool_choice,
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        stop=stop,
        stream=stream,
    )


def _content_block(part: Part) -> dict:
    if isinstance(part, TextPart):
        return {"type": "text", "text": part.text}
    if isinstance(part, ReasoningPart):
        return {"type": "thinking", "thinking": part.text, "signature": ""}
    if isinstance(part, ToolCallPart):
        try:
            arguments = json.loads(part.arguments) if part.arguments else {}
        except Exception:
            arguments = {}
        return {"type": "tool_use", "id": part.id, "name": part.name, "input": arguments}
    if isinstance(part, ToolResultPart):
        return {
            "type": "tool_result",
            "tool_use_id": part.tool_call_id,
            "content": part.content,
            "is_error": part.is_error,
        }
    if isinstance(part, ImagePart):
        if part.url:
            raise Invalid("Image URLs are not supported; use base64 data")
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": part.media_type, "data": part.data},
        }
    raise Invalid(f"Unsupported part type: {type(part).__name__}")


async def _stream(label: str, events: AsyncIterator, chat_request: ChatRequest) -> AsyncIterator[str]:
    message_id = f"msg_{uuid.uuid4().hex}"
    model = chat_request.model or "chat"
    input_tokens = estimate_tokens(chat_request)

    yield _sse("message_start", {
        "type": "message_start",
        "message": {
            "id": message_id,
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": model,
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": 0},
        },
    })

    open_block = None
    index = 0
    finished = False

    try:
        async for event in events:
            if isinstance(event, TextDelta):
                if open_block is None or open_block[1] != "text":
                    if open_block is not None:
                        yield _sse("content_block_stop", {"index": open_block[0]})
                    open_block = (index, "text")
                    yield _sse("content_block_start", {"index": index, "content_block": {"type": "text", "text": ""}})
                    index += 1
                yield _sse("content_block_delta", {"index": open_block[0], "delta": {"type": "text_delta", "text": event.text}})
            elif isinstance(event, ReasoningDelta):
                if open_block is None or open_block[1] != "thinking":
                    if open_block is not None:
                        yield _sse("content_block_stop", {"index": open_block[0]})
                    open_block = (index, "thinking")
                    yield _sse("content_block_start", {"index": index, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
                    index += 1
                yield _sse("content_block_delta", {"index": open_block[0], "delta": {"type": "thinking_delta", "thinking": event.text}})
            elif isinstance(event, ToolCall):
                if open_block is not None:
                    yield _sse("content_block_stop", {"index": open_block[0]})
                yield _sse("content_block_start", {"index": index, "content_block": {
                    "type": "tool_use", "id": event.id, "name": event.name, "input": {}
                }})
                yield _sse("content_block_delta", {"index": index, "delta": {"type": "input_json_delta", "partial_json": event.arguments}})
                yield _sse("content_block_stop", {"index": index})
                open_block = None
                index += 1
            elif isinstance(event, Done):
                if open_block is not None:
                    yield _sse("content_block_stop", {"index": open_block[0]})
                    open_block = None
                yield _sse("message_delta", {
                    "type": "message_delta",
                    "delta": {"stop_reason": _stop_reason(event.finish), "stop_sequence": None},
                    "usage": {"input_tokens": event.usage.input_tokens or input_tokens,
                              "output_tokens": event.usage.output_tokens},
                })
                yield _sse("message_stop", {"type": "message_stop"})
                finished = True
                return
    except asyncio.CancelledError:
        raise
    except RouterError as exc:
        yield _sse("error", {"type": "error", "error": {"type": _error_type(exc), "message": exc.message}})
        return
    except Exception:  # noqa: BLE001 - stream errors become an Anthropic error event
        _log.exception("Messages stream failed")
        yield _sse("error", {"type": "error", "error": {"type": "api_error", "message": "internal server error"}})
        return
    finally:
        aclose = getattr(events, "aclose", None)
        if aclose is not None:
            await aclose()


@router.post("/v1/messages")
async def messages(request: Request, _=Depends(require_token)):
    services = request.app.state.services
    body = await _read_body(request)
    chat_request = _parse_request(body)
    label, events = await services.dispatcher.chat(chat_request)
    if chat_request.stream:
        return StreamingResponse(
            _stream(label, events, chat_request),
            media_type="text/event-stream",
            headers={"X-LocalRouter-Backend": label},
        )
    result = await collect(events)
    return JSONResponse(
        content={
            "id": f"msg_{uuid.uuid4().hex}",
            "type": "message",
            "role": "assistant",
            "content": [_content_block(part) for part in result.parts],
            "model": chat_request.model or "chat",
            "stop_reason": _stop_reason(result.finish),
            "stop_sequence": None,
            "usage": {
                "input_tokens": result.usage.input_tokens or estimate_tokens(chat_request),
                "output_tokens": result.usage.output_tokens,
            },
        },
        headers={"X-LocalRouter-Backend": label},
    )


@router.post("/v1/messages/count_tokens")
async def count_tokens(request: Request, _=Depends(require_token)):
    services = request.app.state.services
    body = await _read_body(request)
    chat_request = dataclasses.replace(_parse_request(body), stream=False)
    return {"input_tokens": await services.dispatcher.count_tokens(chat_request)}
