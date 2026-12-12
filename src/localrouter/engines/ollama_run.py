"""Runner for the decision, embedding and cleanup slots."""

import asyncio
import json
from collections.abc import Callable

import httpx

from ..core.errors import BackendUnavailable, Invalid, RouterError
from ..core.run import RunRequest, RunResult

# Ollama route for each public route this runner serves.
# Cleanup uses /api/generate with a raw prompt built from the old S1-mini service.
ROUTES = {"/v1/systemone": "/v1/systemone", "/v1/embeddings": "/v1/embeddings"}
TIMEOUT = httpx.Timeout(120.0, connect=10.0)

# S1-mini system prompt: required by the model card, word for word.
_SYSTEM_PROMPT = (
    "You are a text normalizer for speech-to-text transcripts. The input begins "
    "with a control line specifying the styling, structure, and context settings; "
    "clean the transcript to match those settings and output only the cleaned text."
)


def _cleanup_prompt(text: str, styling: str, structure: str, context: str) -> str:
    """Build the exact raw prompt the old S1-mini service sent to Ollama.

    The Qwen3 two-message non-thinking chat template is:
      <|im_start|>system\\n<system><|im_end|>\\n
      <|im_start|>user\\n<user><|im_end|>\\n
      <|im_start|>assistant\\n<think>\\n\\n</think>\\n\\n
    """
    control = f"[Styling: {styling}] [Structure: {structure}] [Context: {context}]"
    user_content = f"{control}\n{text}"
    return (
        f"<|im_start|>system\n{_SYSTEM_PROMPT}<|im_end|>\n"
        f"<|im_start|>user\n{user_content}<|im_end|>\n"
        f"<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )


class OllamaRunner:
    """Replaces `model` with the Ollama model name and returns Ollama's reply bytes."""

    label = "local:ollama"

    def __init__(self, client: httpx.AsyncClient, url: Callable[[], str], model: str,
                 error_for: Callable[[int, str, str | None], RouterError],
                 slot: str = "decision") -> None:
        self._client = client
        self._url = url
        self._model = model
        self._error_for = error_for
        self._slot = slot

    async def run(self, request: RunRequest) -> RunResult:
        if self._slot == "cleanup":
            return await self._run_cleanup(request)
        path = ROUTES.get(request.route)
        if path is None or request.json is None:
            raise Invalid(f"Ollama cannot serve {request.route} with this body")
        base = await asyncio.to_thread(self._url)
        try:
            response = await self._client.post(f"{base}{path}", json={**request.json, "model": self._model},
                                               timeout=TIMEOUT)
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama failed: {error}") from error
        if response.status_code >= 400:
            raise self._error_for(response.status_code, response.text[:200], self._model)
        return RunResult(response.content, response.headers.get("content-type", "application/json").split(";")[0])

    async def _run_cleanup(self, request: RunRequest) -> RunResult:
        """Build the raw S1-mini prompt and call /api/generate with raw=true, stream=false."""
        if request.json is None:
            raise Invalid("cleanup needs a JSON body")
        text = request.json.get("text")
        if not isinstance(text, str) or not text:
            raise Invalid("cleanup text is required")
        styling = request.json.get("styling", "casual")
        structure = request.json.get("structure", "prose")
        context = request.json.get("context", "general")
        prompt = _cleanup_prompt(text, styling, structure, context)
        body = {
            "model": self._model,
            "prompt": prompt,
            "raw": True,
            "stream": False,
            "options": {
                "temperature": 0,
                "repeat_penalty": 1.0,
                "num_ctx": 4096,
                "num_gpu": 0,
            },
        }
        base = await asyncio.to_thread(self._url)
        try:
            response = await self._client.post(f"{base}/api/generate", json=body, timeout=TIMEOUT)
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Ollama failed: {error}") from error
        if response.status_code >= 400:
            raise self._error_for(response.status_code, response.text[:200], self._model)
        try:
            piece = response.json()
        except (ValueError, UnicodeError) as error:
            raise BackendUnavailable(f"Ollama returned invalid JSON: {error}") from error
        if piece.get("error"):
            raise BackendUnavailable(f"Ollama error: {piece['error']}")
        cleaned = (piece.get("response") or "").strip()
        reply = json.dumps({"text": cleaned, "model": self._model})
        return RunResult(reply.encode("utf-8"), "application/json")
