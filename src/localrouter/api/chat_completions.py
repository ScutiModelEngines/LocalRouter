"""OpenAI Chat Completions router."""

import json
import logging
import time
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..auth import require_token
from ..core.errors import Invalid, RouterError
from ..core.types import (
    ChatRequest,
    Done,
    ImagePart,
    Message,
    ReasoningDelta,
    ReasoningPart,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolDef,
    ToolResultPart,
    collect,
)
from ..services import Services

_log = logging.getLogger("uvicorn.error")

router = APIRouter()


def error_body(error: RouterError) -> dict:
    error_type = "server_error" if error.status >= 500 else "invalid_request_error"
    return {"error": {"message": error.message, "type": error_type, "code": error.code}}


async def _read_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise Invalid("Invalid JSON")
    if not isinstance(body, dict):
        raise Invalid("Request body must be a JSON object")
    return body


def _image_part(value) -> ImagePart:
    if isinstance(value, str):
        url, media_type = value, ""
    elif isinstance(value, dict):
        url, media_type = value.get("url", ""), value.get("media_type", "")
    else:
        url, media_type = "", ""
    if url.startswith("data:"):
        header, _, data = url.partition(",")
        media_type = header[len("data:"):].split(";")[0]
        return ImagePart(media_type=media_type, data=data)
    return ImagePart(media_type=media_type, url=url)


def _content_parts(content, role, item) -> list:
    if role == "tool":
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        text = content if isinstance(content, str) else ""
        return [ToolResultPart(tool_call_id=item.get("tool_call_id", ""), content=text)]
    parts = []
    if content is not None:
        if isinstance(content, str):
            parts.append(TextPart(text=content))
        else:
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    parts.append(TextPart(text=part.get("text", "")))
                elif part.get("type") == "image_url":
                    parts.append(_image_part(part.get("image_url")))
    if role == "assistant":
        for tc in item.get("tool_calls") or []:
            if isinstance(tc, dict) and tc.get("type") == "function":
                fn = tc.get("function") or {}
                parts.append(
                    ToolCallPart(
                        id=tc.get("id", ""),
                        name=fn.get("name", ""),
                        arguments=fn.get("arguments", "{}"),
                    )
                )
    return parts


def _parse_messages(body: dict):
    system_parts = []
    messages = []
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        raise Invalid("messages must be a non-empty list")
    for item in raw:
        if not isinstance(item, dict):
            raise Invalid("Each message must be an object")
        role = item.get("role")
        if role not in ("system", "developer", "user", "assistant", "tool"):
            raise Invalid(f"Unsupported message role: {role!r}")
        parts = _content_parts(item.get("content"), role, item)
        if role in ("system", "developer"):
            text = "".join(p.text for p in parts if isinstance(p, TextPart))
            if text:
                system_parts.append(text)
        else:
            messages.append(Message(role=role, parts=tuple(parts)))
    return "\n".join(system_parts), tuple(messages)


def _parse_tools(tools) -> tuple:
    result = []
    for item in tools or []:
        if not isinstance(item, dict) or item.get("type") != "function":
            continue
        fn = item.get("function") or {}
        result.append(
            ToolDef(
                name=fn.get("name", ""),
                description=fn.get("description", ""),
                parameters=fn.get("parameters", {}),
            )
        )
    return tuple(result)


def _parse_stop(stop) -> tuple:
    if stop is None:
        return ()
    if isinstance(stop, str):
        return (stop,)
    return tuple(stop)


def _tool_choice(raw) -> str:
    if raw is None:
        return "auto"
    if isinstance(raw, str):
        return raw
    function = raw.get("function") if isinstance(raw, dict) else None
    if isinstance(function, dict) and isinstance(function.get("name"), str):
        return function["name"]
    raise Invalid("tool_choice must be a string or a function object")


def _include_usage(body: dict) -> bool:
    opts = body.get("stream_options")
    return bool(isinstance(opts, dict) and opts.get("include_usage"))


def _parse_request(body: dict):
    model = body.get("model")
    system, messages = _parse_messages(body)
    return (
        ChatRequest(
            model=model,
            messages=messages,
            system=system,
            tools=_parse_tools(body.get("tools")),
            tool_choice=_tool_choice(body.get("tool_choice")),
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            max_tokens=body.get("max_tokens")
            if body.get("max_tokens") is not None
            else body.get("max_completion_tokens"),
            stop=_parse_stop(body.get("stop")),
            stream=bool(body.get("stream", False)),
        ),
        model,
    )


def _chat_id() -> str:
    return f"chatcmpl-{uuid.uuid4().hex}"


def _created() -> int:
    return int(time.time())


def _message_from_result(result) -> dict:
    content_parts = []
    reasoning_parts = []
    tool_calls = []
    for part in result.parts:
        if isinstance(part, TextPart):
            content_parts.append(part.text)
        elif isinstance(part, ReasoningPart):
            reasoning_parts.append(part.text)
        elif isinstance(part, ToolCallPart):
            tool_calls.append(
                {
                    "id": part.id,
                    "type": "function",
                    "function": {"name": part.name, "arguments": part.arguments},
                }
            )
    content = "".join(content_parts) or None
    reasoning = "".join(reasoning_parts) or None
    message = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _non_stream_body(chat_id: str, model: str, created: int, result) -> dict:
    return {
        "id": chat_id,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": _message_from_result(result),
                "finish_reason": result.finish,
            }
        ],
        "usage": {
            "prompt_tokens": result.usage.input_tokens,
            "completion_tokens": result.usage.output_tokens,
            "total_tokens": result.usage.input_tokens + result.usage.output_tokens,
        },
    }


async def _stream_events(events, chat_id: str, model: str, created: int, include_usage: bool):
    sent_role = False
    tool_index = 0
    aclose = getattr(events, "aclose", None)
    try:
        async for event in events:
            chunk = {
                "id": chat_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
            }
            delta = chunk["choices"][0]["delta"]
            if not sent_role:
                delta["role"] = "assistant"
                sent_role = True
            if isinstance(event, TextDelta):
                delta["content"] = event.text
            elif isinstance(event, ReasoningDelta):
                delta["reasoning_content"] = event.text
            elif isinstance(event, ToolCall):
                delta["tool_calls"] = [
                    {
                        "index": tool_index,
                        "id": event.id,
                        "type": "function",
                        "function": {"name": event.name, "arguments": event.arguments},
                    }
                ]
                tool_index += 1
            elif isinstance(event, Done):
                chunk["choices"][0]["finish_reason"] = event.finish
                if include_usage:
                    chunk["usage"] = {
                        "prompt_tokens": event.usage.input_tokens,
                        "completion_tokens": event.usage.output_tokens,
                        "total_tokens": event.usage.input_tokens + event.usage.output_tokens,
                    }
                yield f"data: {json.dumps(chunk)}\n\n"
                yield "data: [DONE]\n\n"
                return
            yield f"data: {json.dumps(chunk)}\n\n"
        yield "data: [DONE]\n\n"
    except RouterError as exc:
        yield f"data: {json.dumps(error_body(exc))}\n\n"
        yield "data: [DONE]\n\n"
    except Exception:  # noqa: BLE001 - convert any stream failure to an OpenAI error chunk
        _log.exception("Chat stream failed")
        body = {"error": {"message": "internal server error", "type": "server_error", "code": "server_error"}}
        yield f"data: {json.dumps(body)}\n\n"
        yield "data: [DONE]\n\n"
    finally:
        if aclose is not None:
            try:
                await aclose()
            except Exception:
                pass


@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    services: Services = request.app.state.services
    await require_token(request)
    body = await _read_body(request)
    chat_request, model = _parse_request(body)

    try:
        backend_label, events = await services.dispatcher.chat(chat_request)
    except RouterError as exc:
        return JSONResponse(status_code=exc.status, content=error_body(exc))

    headers = {"X-LocalRouter-Backend": backend_label}
    model_name = model or "chat"

    if chat_request.stream:
        return StreamingResponse(
            _stream_events(events, _chat_id(), model_name, _created(), _include_usage(body)),
            media_type="text/event-stream",
            headers=headers,
        )

    try:
        result = await collect(events)
    except RouterError as exc:
        return JSONResponse(status_code=exc.status, content=error_body(exc), headers=headers)
    return JSONResponse(
        content=_non_stream_body(_chat_id(), model_name, _created(), result),
        headers=headers,
    )
