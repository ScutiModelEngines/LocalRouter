"""Internal chat requests, results, and streaming events."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

from .errors import BackendUnavailable


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    media_type: str
    data: str = ""
    url: str = ""


@dataclass(frozen=True)
class ToolCallPart:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolResultPart:
    tool_call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class ReasoningPart:
    text: str


Part = TextPart | ImagePart | ToolCallPart | ToolResultPart | ReasoningPart


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant", "tool"]
    parts: tuple[Part, ...]


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    parameters: dict


@dataclass(frozen=True)
class ChatRequest:
    model: str | None
    messages: tuple[Message, ...]
    system: str = ""
    tools: tuple[ToolDef, ...] = ()
    tool_choice: str = "auto"
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    stop: tuple[str, ...] = ()
    stream: bool = False


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ReasoningDelta:
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Done:
    finish: Literal["stop", "length", "tool_calls"]
    usage: Usage


ChatEvent = TextDelta | ReasoningDelta | ToolCall | Done


@dataclass(frozen=True)
class ChatResult:
    parts: tuple[Part, ...]
    finish: str
    usage: Usage


async def collect(events: AsyncIterator[ChatEvent]) -> ChatResult:
    """Coalesce adjacent deltas of the same type and preserve part order."""
    parts: list[Part] = []
    fragments: list[str] = []
    part_type: type[TextPart] | type[ReasoningPart] | None = None
    result: ChatResult | None = None

    async for event in events:
        if result is not None:
            raise BackendUnavailable("Backend stream continued after completion")

        if isinstance(event, (TextDelta, ReasoningDelta)):
            next_type = TextPart if isinstance(event, TextDelta) else ReasoningPart
            if part_type is not None and part_type is not next_type:
                parts.append(part_type("".join(fragments)))
                fragments.clear()
            part_type = next_type
            fragments.append(event.text)
            continue

        if part_type is not None:
            parts.append(part_type("".join(fragments)))
            fragments.clear()
            part_type = None

        if isinstance(event, Done):
            result = ChatResult(tuple(parts), event.finish, event.usage)
        else:
            parts.append(ToolCallPart(event.id, event.name, event.arguments))

    if result is None:
        raise BackendUnavailable("Backend stream ended without a completion event")
    return result


def estimate_tokens(request: ChatRequest) -> int:
    """Estimate one token per four input characters, rounded up."""
    characters = len(request.system)
    for message in request.messages:
        for part in message.parts:
            if isinstance(part, (TextPart, ReasoningPart)):
                characters += len(part.text)
            elif isinstance(part, ToolCallPart):
                characters += len(part.id) + len(part.name) + len(part.arguments)
            elif isinstance(part, ToolResultPart):
                characters += len(part.tool_call_id) + len(part.content)

    for tool in request.tools:
        schema = json.dumps(tool.parameters, ensure_ascii=False, separators=(",", ":"))
        characters += len(tool.name) + len(tool.description) + len(schema)

    return (characters + 3) // 4
