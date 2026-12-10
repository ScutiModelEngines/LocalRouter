"""OpenAI-compatible speech synthesis through the speech slot."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ..auth import require_token
from ..core.errors import Invalid
from ..core.run import RunRequest
from .run_common import respond

router = APIRouter()
ROUTE = "/v1/audio/speech"


@router.post(ROUTE)
async def speech(request: Request) -> Response:
    await require_token(request)
    try:
        body = await request.json()
    except ValueError as error:
        raise Invalid("The request body must be a JSON object") from error
    if not isinstance(body, dict):
        raise Invalid("The request body must be a JSON object")

    text = body.get("input")
    if not isinstance(text, str) or not 1 <= len(text) <= 5000:
        raise Invalid("input must be a string with 1 to 5000 characters")
    voice = body.get("voice")
    if not isinstance(voice, str) or not voice:
        raise Invalid("voice must be a non-empty string")
    if body.get("response_format", "wav") != "wav":
        raise Invalid("only wav is supported")

    payload = {"input": text, "voice": voice, "response_format": "wav"}
    if "speed" in body:
        speed = body["speed"]
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2:
            raise Invalid("speed must be a number between 0.5 and 2")
        payload["speed"] = speed

    model = body.get("model")
    return await respond(request, "speech", RunRequest(ROUTE, model if isinstance(model, str) else None, json=payload))
