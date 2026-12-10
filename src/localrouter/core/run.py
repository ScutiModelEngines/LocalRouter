"""Run path contracts: one pass-through request shape for every non-chat slot."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class RunFile:
    """One uploaded file: the multipart field name it arrived under."""

    field: str
    filename: str
    media_type: str
    data: bytes


@dataclass(frozen=True)
class RunRequest:
    route: str                      # public path, e.g. "/v1/embeddings"
    model: str | None               # what the caller sent
    json: dict | None = None        # JSON body without "model"
    form: dict[str, str] = field(default_factory=dict)   # multipart text fields without "model"
    files: tuple[RunFile, ...] = ()


@dataclass(frozen=True)
class RunResult:
    body: bytes
    media_type: str                 # "application/json", "audio/wav", "image/png"
    status: int = 200


class Runner(Protocol):
    label: str

    async def run(self, request: RunRequest) -> RunResult: ...
