"""Common response helper for non-chat slots."""

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from ..auth import require_token
from ..core.errors import Invalid, RouterError
from ..core.run import RunRequest
from .chat_completions import error_body


async def respond_json(request: Request, route: str, slot: str) -> Response:
    """Pass a JSON body through to a slot. `model` may name the slot or the active model."""
    await require_token(request)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        error = Invalid("The request body must be a JSON object")
        return JSONResponse(status_code=error.status, content=error_body(error))
    model = body.pop("model", None)
    return await respond(request, slot, RunRequest(route, model if isinstance(model, str) else None, json=body))


async def respond(request: Request, slot: str, run_request: RunRequest) -> Response:
    """Authenticate, call dispatcher.run, set header, and return Response or OpenAI error."""
    services = request.app.state.services
    await require_token(request)

    try:
        label, result = await services.dispatcher.run(slot, run_request)
    except RouterError as exc:
        return JSONResponse(status_code=exc.status, content=error_body(exc))

    return Response(
        content=result.body,
        media_type=result.media_type,
        status_code=result.status,
        headers={"X-LocalRouter-Backend": label},
    )
