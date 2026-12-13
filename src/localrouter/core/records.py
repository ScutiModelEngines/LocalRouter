"""Records stored by LocalRouter or loaded from its model catalog."""

from dataclasses import dataclass, field
from typing import Literal

SLOTS = ("chat", "speech", "transcription", "embedding", "rerank", "image", "video", "music", "decision", "ocr", "cleanup")


@dataclass(frozen=True)
class Requirements:
    ram_mb: int = 0
    vram_mb: int = 0
    gpu: bool = False
    cpu_flags: tuple[str, ...] = ()
    arch: tuple[str, ...] = ()


@dataclass(frozen=True)
class Build:
    quant: str
    file_mb: int
    note: str
    engines: dict[str, dict[str, str]]
    requires: Requirements


@dataclass(frozen=True)
class ModelEntry:
    name: str
    title: str
    slot: str
    repo: str
    capabilities: frozenset[str]
    builds: tuple[Build, ...]

    def build(self, quant: str) -> Build:
        for build in self.builds:
            if build.quant == quant:
                return build
        raise KeyError(quant)

    def engines(self, quant: str) -> tuple[str, ...]:
        return tuple(self.build(quant).engines)

    def options(self, quant: str, engine: str) -> dict[str, str]:
        return self.build(quant).engines[engine]

    def source(self, quant: str, engine: str) -> str:
        options = self.options(quant, engine)
        if engine == "ollama":
            return options.get("model") or f"hf.co/{self.repo}:{quant}"
        if engine == "worker":
            return f"{options['path']}#{options['files']}"  # builds sharing a folder (piper voices) stay apart
        return f"{self.repo}/{options['ref']}"


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""
    warning: str = ""


@dataclass(frozen=True)
class BackendRef:
    kind: Literal["local", "connection"]
    connection_id: int | None = None
    remote_model: str = ""


@dataclass(frozen=True)
class SlotConfig:
    name: str
    model: str | None = None
    quant: str | None = None
    engine: str | None = None
    backends: tuple[BackendRef, ...] = ()


@dataclass(frozen=True)
class Connection:
    id: int
    name: str
    url: str
    token: str | None = field(repr=False)


@dataclass(frozen=True)
class ApiToken:
    id: int
    name: str
    created_at: float
    last_used_at: float | None
