"""Runner for the decision and embedding slots: the caller's JSON goes to Ollama unchanged."""

import asyncio
from collections.abc import Callable

import httpx

from ..core.errors import BackendUnavailable, Invalid, RouterError
from ..core.run import RunRequest, RunResult

# Ollama route for each public route this runner serves.
ROUTES = {"/v1/systemone": "/v1/systemone", "/v1/embeddings": "/v1/embeddings"}
TIMEOUT = httpx.Timeout(120.0, connect=10.0)


class OllamaRunner:
    """Replaces `model` with the Ollama model name and returns Ollama's reply bytes."""

    label = "local:ollama"

    def __init__(self, client: httpx.AsyncClient, url: Callable[[], str], model: str,
                 error_for: Callable[[int, str, str | None], RouterError]) -> None:
        self._client = client
        self._url = url
        self._model = model
        self._error_for = error_for

    async def run(self, request: RunRequest) -> RunResult:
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
