"""Remote connection runner: replays a non-chat run request against an OpenAI-compatible server."""

import httpx

from ..core.local_url import REFUSED, is_local_url
from ..core.errors import BackendBusy, BackendRejected, BackendUnavailable
from ..core.records import Connection
from ..core.run import RunRequest, RunResult

# Non-chat slots are not streamed: one request, one full reply body.
RUN_TIMEOUT = httpx.Timeout(120.0, connect=10.0, read=120.0)


class ConnectionRunner:
    """Sends the caller's route unchanged, with `model` replaced by the remote model name.

    URL rule mirrors ConnectionBackend._url: the route already carries `/v1`, so it is
    appended once and a connection URL ending in `/v1` is honored.
    """

    def __init__(self, client: httpx.AsyncClient, connection: Connection, remote_model: str) -> None:
        self.client = client
        self.connection = connection
        self.remote_model = remote_model
        self.label = f"connection:{connection.name}"

    async def run(self, request: RunRequest) -> RunResult:
        kwargs: dict = {"timeout": RUN_TIMEOUT}
        if request.json is not None or not (request.files or request.form):
            kwargs["json"] = self._json_body(request)
        else:
            kwargs["data"] = self._form_fields(request)
            kwargs["files"] = [
                (part.field, (part.filename, part.data, part.media_type)) for part in request.files
            ]
        headers = {}
        if self.connection.token:
            headers["authorization"] = f"Bearer {self.connection.token}"

        try:
            response = await self.client.post(self._url(request.route), headers=headers, **kwargs)
        except httpx.HTTPError as error:
            raise BackendUnavailable(f"Connection {self.connection.name} failed: {error}") from error

        if response.status_code >= 400:
            self._raise_for_status(response)
        return RunResult(
            body=response.content,
            media_type=_media_type(response.headers.get("content-type")),
            status=response.status_code,
        )

    # ------------------------------------------------------------------ helpers

    def _json_body(self, request: RunRequest) -> dict:
        body = dict(request.json or {})
        body["model"] = self.remote_model
        return body

    def _form_fields(self, request: RunRequest) -> dict[str, str]:
        fields = dict(request.form)
        fields["model"] = self.remote_model
        return fields

    def _url(self, route: str) -> str:
        if not is_local_url(self.connection.url):  # rows saved before this rule
            raise BackendUnavailable(f"Connection {self.connection.name}: {REFUSED}")
        base = self.connection.url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        if base.endswith("/v1") and path.startswith("/v1"):
            return base + path[len("/v1"):]
        return base + path

    def _raise_for_status(self, response: httpx.Response) -> None:
        status = response.status_code
        if status in (429, 503):
            raise BackendBusy(f"Connection {self.connection.name} is busy ({status})")
        if status >= 500:
            raise BackendUnavailable(f"Connection {self.connection.name} failed with {status}")
        if status in (401, 403):
            # Never echo the body of an auth failure: it can carry the token.
            raise BackendRejected(status, f"Connection {self.connection.name} refused the request ({status})")
        raise BackendRejected(status, f"Connection {self.connection.name} refused the request: "
                                     f"{_error_text(response)}")


def _error_text(response: httpx.Response) -> str:
    text = response.content.decode("utf-8", "replace").strip()
    return text[:200] if text else "no detail"


def _media_type(header: str | None) -> str:
    if not header:
        return "application/octet-stream"
    return header.split(";")[0].strip() or "application/octet-stream"
