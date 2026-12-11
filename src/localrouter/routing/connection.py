"""Remote connection backend: an OpenAI-compatible server reached over HTTP."""

from collections.abc import AsyncIterator

import httpx

from ..core.local_url import REFUSED, is_local_url
from ..core.errors import BackendBusy, BackendRejected, BackendUnavailable
from ..core.records import Connection
from ..core.types import ChatEvent, ChatRequest
from ..core.openai_wire import events_from_openai_sse, to_openai_body


class ConnectionBackend:
    """Talks OpenAI chat completions to a remote server.

    The connection URL may already end in `/v1`; the path is appended once.
    """

    def __init__(self, client, connection: Connection, remote_model: str) -> None:
        self.client = client
        self.connection = connection
        self.remote_model = remote_model
        self.label = f"connection:{connection.name}"

    async def chat(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        body = to_openai_body(request, self.remote_model)
        headers = {"content-type": "application/json"}
        if self.connection.token:
            headers["authorization"] = f"Bearer {self.connection.token}"

        try:
            async with self.client.stream("POST", self._url(), json=body, headers=headers,
                                         timeout=httpx.Timeout(120.0, connect=10.0, read=120.0)) as response:
                if response.status_code >= 400:
                    await self._raise_for_status(response)
                lines = response.aiter_lines()
                async for event in events_from_openai_sse(lines):
                    yield event
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Connection {self.connection.name} failed: {error}") from error
        except ValueError as error:
            raise BackendUnavailable(
                f"Connection {self.connection.name} sent an unreadable stream: {error}") from error

    async def count_tokens(self, request: ChatRequest) -> int | None:
        """No tokenizer on the wire; the dispatcher falls back to the estimate."""
        return None

    # ------------------------------------------------------------------ helpers

    def _url(self) -> str:
        if not is_local_url(self.connection.url):  # rows saved before this rule
            raise BackendUnavailable(f"Connection {self.connection.name}: {REFUSED}")
        base = self.connection.url.rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/chat/completions"
        return f"{base}/v1/chat/completions"

    async def _raise_for_status(self, response: httpx.Response) -> None:
        status = response.status_code
        if status in (429, 503):
            raise BackendBusy(f"Connection {self.connection.name} is busy ({status})")
        if status >= 500:
            raise BackendUnavailable(f"Connection {self.connection.name} failed with {status}")
        if status in (401, 403):
            # Never echo the body of an auth failure: it can carry the token.
            raise BackendRejected(status, f"Connection {self.connection.name} refused the request ({status})")
        message = await self._error_text(response)
        raise BackendRejected(status, f"Connection {self.connection.name} refused the request: {message}")

    async def _error_text(self, response: httpx.Response) -> str:
        try:
            body = await response.aread()
        except httpx.HTTPError:
            return "no detail"
        text = body.decode("utf-8", "replace").strip()
        return text[:200] if text else "no detail"
