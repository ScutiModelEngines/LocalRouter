"""Model catalog: one JSON file per model in `configs/models/`. See `configs/README.md`.

A model lists its builds (original or quantized) and the slot it serves. Each build lists the engines that can run it
and what the machine must have; which engine runs is chosen by the user, not by the catalog."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .core.records import Build, ModelEntry, Requirements

CAPABILITIES = frozenset({"tools", "thinking", "vision"})
ENGINES = frozenset({"ollama", "llamacpp", "worker"})
SLOT_NAMES = ("chat", "speech", "transcription", "embedding", "rerank", "image", "video", "music", "decision", "ocr", "cleanup")
ENGINE_FIELDS = {
    # (required, optional) options of a build
    "ollama": (frozenset(), frozenset({"model", "renderer", "parser"})),
    "llamacpp": (frozenset({"ref", "url"}), frozenset({"prompt", "cpu"})),
    # Worker weights come from the Hugging Face repo or base_url into path below the models folder.
    "worker": (frozenset({"service", "repo", "files", "path"}), frozenset({"revision", "base_url"})),
}
CPU_FEATURES = frozenset({"avx2"})  # llamacpp `cpu`: a CPU flag the build needs (bitnet.cpp's i2_s kernel needs AVX2)
PROMPTS = frozenset({"bitnet"})  # llamacpp `prompt`: how the router writes the conversation for a server without a chat template


class CatalogError(ValueError):
    """A catalog file is wrong. The message names the file."""


def _requires(path: Path, raw: object) -> Requirements:
    """Optional per-build `requires`: what the machine must have for this build (checked by the hardware gate)."""
    if raw is None:
        return Requirements()
    if not isinstance(raw, dict):
        raise CatalogError(f"{path.name}: requires must be an object")
    unknown = set(raw) - {"ram_mb", "vram_mb", "gpu", "cpu_flags", "arch"}
    if unknown:
        raise CatalogError(f"{path.name}: unknown requires field {sorted(unknown)}")
    for key in ("ram_mb", "vram_mb"):
        value = raw.get(key, 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise CatalogError(f"{path.name}: requires.{key} must be a non-negative integer")
    for key in ("gpu",):
        if not isinstance(raw.get(key, False), bool):
            raise CatalogError(f"{path.name}: requires.{key} must be true or false")
    for key in ("cpu_flags", "arch"):
        value = raw.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            raise CatalogError(f"{path.name}: requires.{key} must be a list of non-empty strings")
    return Requirements(raw.get("ram_mb", 0), raw.get("vram_mb", 0), raw.get("gpu", False),
                        tuple(raw.get("cpu_flags", ())), tuple(raw.get("arch", ())))


def _build(path: Path, raw: dict) -> Build:
    engines = raw.get("engines")
    if not isinstance(engines, dict) or not engines:
        raise CatalogError(f"{path.name}: build {raw.get('quant')} must list at least one engine")
    for engine, options in engines.items():
        if engine not in ENGINES:
            raise CatalogError(f"{path.name}: unknown engine '{engine}'")
        required, optional = ENGINE_FIELDS[engine]
        if not isinstance(options, dict) or not required <= set(options) <= required | optional:
            raise CatalogError(f"{path.name}: engine {engine} takes {sorted(required) or 'no options'} and optionally {sorted(optional)}")
        if not all(isinstance(value, str) and value for value in options.values()):
            raise CatalogError(f"{path.name}: engine {engine} options must be non-empty strings")
        if engine == "worker" and "base_url" in options:
            base_url = options["base_url"]
            try:
                url = urlsplit(base_url)
                valid = (
                    url.scheme in ("http", "https")
                    and bool(url.hostname)
                    and not any(char.isspace() for char in base_url)
                    and "?" not in base_url
                    and "#" not in base_url
                    and (url.port is None or url.port > 0)
                )
            except ValueError:
                valid = False
            if not valid:
                raise CatalogError(f"{path.name}: worker base_url must be an absolute HTTP or HTTPS URL without a query or fragment")
        if options.get("prompt", "bitnet") not in PROMPTS:
            raise CatalogError(f"{path.name}: unknown prompt '{options['prompt']}'")
        if options.get("cpu", "avx2") not in CPU_FEATURES:
            raise CatalogError(f"{path.name}: unknown cpu feature '{options['cpu']}'")
    return Build(raw["quant"], int(raw["file_mb"]), raw.get("note", ""), {k: dict(v) for k, v in engines.items()},
                 _requires(path, raw.get("requires")))


def _entry(path: Path) -> ModelEntry:
    try:
        raw = json.loads(path.read_text("utf-8"))
        builds = tuple(_build(path, b) for b in raw["builds"])
        entry = ModelEntry(raw["name"], raw["title"], raw.get("slot", "chat"), raw["repo"],
                           frozenset(raw.get("capabilities", [])), builds)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CatalogError(f"{path.name}: {error}") from error
    if entry.name != path.stem:
        raise CatalogError(f"{path.name}: name '{entry.name}' must equal the file name")
    if entry.slot not in SLOT_NAMES:
        raise CatalogError(f"{path.name}: unknown slot '{entry.slot}'")
    if not entry.capabilities <= CAPABILITIES:
        raise CatalogError(f"{path.name}: unknown capability {sorted(entry.capabilities - CAPABILITIES)}")
    if not builds:
        raise CatalogError(f"{path.name}: no builds")
    if not entry.repo:
        if any("ollama" in b.engines and "model" not in b.engines["ollama"] for b in builds):
            raise CatalogError(f"{path.name}: repo may be empty only when every ollama build names model")
        if any("llamacpp" in b.engines for b in builds):
            raise CatalogError(f"{path.name}: a llamacpp build needs the repo of its GGUF file")
    return entry


def load_catalog(folder: Path) -> dict[str, ModelEntry]:
    """Every model file in `folder`, by name. An empty folder is fine: the router runs with no models."""
    entries = [_entry(path) for path in sorted(folder.glob("*.json"))]
    return {entry.name: entry for entry in entries}
