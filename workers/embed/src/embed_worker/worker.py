"""LocalRouter's embed worker: a thin adapter over the Harrier and Gemma2 embedding libraries.

``load`` builds a library model from the weights folder; ``run`` decodes the request body
(off the event loop), validates it, calls the library and shapes the OpenAI embedding
response. Media are base64 strings in the request and are decoded to bytes here -- a client
string is never handed to a library as media (never a path or a URL).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import struct
from typing import Any

from scuti_emb_gemma2 import DEFAULT_INSTRUCTION as GEMMA_DEFAULT_INSTRUCTION
from scuti_emb_gemma2 import Gemma2Embedder, Item
from scuti_emb_harrier import DEFAULT_INSTRUCTION as HARRIER_DEFAULT_INSTRUCTION
from scuti_emb_harrier import Harrier
from worker_common import RunRequest, RunResult, Worker, WorkerError

_log = logging.getLogger(__name__)

MAX_INPUTS = 2048
MAX_MEDIA = 16

HARRIER_MODEL_ID = "microsoft/harrier-oss-v1-0.6b"
GEMMA2_MODEL_ID = "google/embeddinggemma-2"
GEMMA2_DEFAULT_DIMENSIONS = 768
GEMMA2_DIMENSION_CHOICES = (768, 512, 256, 128)

INPUT_TYPES = ("document", "query")
ENCODING_FORMATS = ("float", "base64")


class EmbedWorker(Worker):
    """One embedding model (Harrier or Gemma2) at a time, serving ``/v1/embeddings``."""

    slot = "embedding"

    def __init__(self) -> None:
        super().__init__()
        self._model: Any = None
        self._library: str | None = None  # "harrier" or "gemma2"

    # ------------------------------------------------------------------ load / unload

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant_model = options.get("quant_model")
        build = options.get("quant", "bfloat16")
        if quant_model not in (HARRIER_MODEL_ID, GEMMA2_MODEL_ID):
            raise WorkerError(422, "unknown embedding quant_model")
        if build != "bfloat16":
            raise WorkerError(422, "embedding requires the bfloat16 build")
        try:
            await self.unload()
            if quant_model == HARRIER_MODEL_ID:
                self._model = await Harrier.load(path, build, device="cuda")
                self._library = "harrier"
            else:
                self._model = await Gemma2Embedder.load(path, build, device="cuda")
                self._library = "gemma2"
        except WorkerError:
            raise
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except FileNotFoundError as exc:
            raise WorkerError(409, "embedding weights are missing") from exc
        except RuntimeError as exc:
            _log.exception("embed load failed")
            raise WorkerError(503, "embedding model failed to load") from exc
        except Exception as exc:  # any other engine failure is a load failure
            _log.exception("embed load failed")
            raise WorkerError(503, "embedding model failed to load") from exc

    async def unload(self) -> None:
        if self._model is not None:
            try:
                await self._model.unload()  # frees GPU memory through the library
            except Exception as exc:
                _log.exception("embed unload failed")
                raise WorkerError(503, "embedding model failed to unload") from exc
        self._model = None
        self._library = None
        self.model, self.quant, self.options = None, None, {}

    # ------------------------------------------------------------------ run

    async def run(self, request: RunRequest) -> RunResult:
        model = self._model
        if model is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/embeddings":
            raise WorkerError(422, f"unknown route {request.route!r}")
        payload = request.json
        if not isinstance(payload, dict):
            raise WorkerError(422, "request body must be a JSON object")

        # CPU-heavy body decoding (base64 media) runs off the event loop.
        try:
            items, input_type, dimensions, encoding_format = await asyncio.to_thread(
                _parse_request, payload, self._library
            )
        except WorkerError:
            raise
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc

        instruction = (
            None
            if input_type == "document"
            else (HARRIER_DEFAULT_INSTRUCTION if self._library == "harrier" else GEMMA_DEFAULT_INSTRUCTION)
        )

        try:
            if self._library == "harrier":
                result = await model.embed([item.text for item in items], instruction=instruction)
            else:
                result = await model.embed(
                    items,
                    instruction=instruction,
                    dimensions=dimensions if dimensions is not None else GEMMA2_DEFAULT_DIMENSIONS,
                )
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            _log.exception("embedding failed")
            raise WorkerError(502, "embedding failed") from exc
        except Exception as exc:  # any other inference failure
            _log.exception("embedding failed")
            raise WorkerError(502, "embedding failed") from exc

        data: list[dict[str, Any]] = []
        for index, vector in enumerate(result.vectors):
            if encoding_format == "base64":
                embedding = base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")
            else:
                embedding = [float(value) for value in vector]
            data.append({"object": "embedding", "index": index, "embedding": embedding})

        response: dict[str, Any] = {
            "object": "list",
            "data": data,
            "model": request.model,
            "usage": {"prompt_tokens": result.tokens, "total_tokens": result.tokens},
            "truncated": result.truncated,
        }
        return RunResult(
            body=json.dumps(response, ensure_ascii=False).encode("utf-8"),
            media_type="application/json",
        )


# ------------------------------------------------------------------ request parsing

def _parse_request(payload: dict[str, Any], library: str) -> tuple[list[Item], str, int | None, str]:
    raw_input = payload.get("input")
    input_type = payload.get("input_type", "document")
    dimensions = payload.get("dimensions")
    encoding_format = payload.get("encoding_format", "float")

    if input_type not in INPUT_TYPES:
        raise ValueError('input_type must be "document" or "query"')
    if encoding_format not in ENCODING_FORMATS:
        raise ValueError('encoding_format must be "float" or "base64"')
    if dimensions is not None:
        if not isinstance(dimensions, int) or isinstance(dimensions, bool):
            raise ValueError("dimensions must be an integer")
        if library == "harrier":
            if dimensions != 1024:
                raise ValueError("Harrier only supports 1024 dimensions")
        elif dimensions not in GEMMA2_DIMENSION_CHOICES:
            raise ValueError("dimensions must be one of 768, 512, 256, 128")

    items = _to_items(raw_input, allow_media=library != "harrier")
    return items, input_type, dimensions, encoding_format


def _to_items(raw_input: Any, *, allow_media: bool) -> list[Item]:
    if isinstance(raw_input, str):
        raw = [raw_input]
    elif isinstance(raw_input, dict):
        raw = [raw_input]
    elif isinstance(raw_input, list):
        raw = raw_input
    else:
        raise ValueError("input must be a string, an item object, or a list of strings/items")

    if not raw:
        raise ValueError("input must not be empty")
    if len(raw) > MAX_INPUTS:
        raise ValueError(f"at most {MAX_INPUTS} inputs per request")

    items: list[Item] = []
    media_count = 0
    for element in raw:
        if isinstance(element, str):
            items.append(Item(text=element))
        elif isinstance(element, dict):
            text = element.get("text")
            if text is not None and not isinstance(text, str):
                raise ValueError("text must be a string")
            media: dict[str, tuple[bytes, ...]] = {}
            for field in ("images", "audio", "videos"):
                value = element.get(field)
                if value is None:
                    continue
                if not isinstance(value, list):
                    raise ValueError("media fields must be lists")
                if value and not allow_media:
                    raise ValueError("Harrier does not support media inputs")
                media_count += len(value)
                if media_count > MAX_MEDIA:
                    raise ValueError(f"at most {MAX_MEDIA} media items per request")
                media[field] = tuple(_decode_base64(item) for item in value)
            items.append(Item(text=text, **media))
        else:
            raise ValueError("input must be a string, an item object, or a list of strings/items")
    return items


def _decode_base64(value: Any) -> bytes:
    if not isinstance(value, str):
        raise ValueError("media items must be base64 strings")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64 media item") from exc
