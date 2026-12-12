"""OpenAI-compatible speech synthesis through the speech slot."""

import base64
import binascii

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ..auth import require_token
from ..core.errors import Invalid
from ..core.run import RunFile, RunRequest
from .run_common import respond

router = APIRouter()
ROUTE = "/v1/audio/speech"
MAX_REFERENCE = 10_000_000  # bytes of WAV; the model wants a 5 to 30 second clip


def _reference(body: dict) -> tuple[RunFile, str]:
    """A one-call voice to clone: a base64 (or data: URL) WAV clip and exactly what it says."""
    audio, said = body.get("reference_audio_base64"), body.get("reference_text")
    if not isinstance(audio, str) or not isinstance(said, str) or not said.strip() or len(said) > 2000:
        raise Invalid("reference_audio_base64 and reference_text (1 to 2000 characters) go together")
    if "voice" in body:
        raise Invalid("send either voice or a reference clip, not both")
    try:
        wav = base64.b64decode(audio.split(",", 1)[-1] if audio.startswith("data:") else audio, validate=True)
    except (binascii.Error, ValueError) as error:
        raise Invalid("reference_audio_base64 is not valid base64") from error
    if len(wav) > MAX_REFERENCE or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise Invalid("the reference clip must be a WAV file of at most 10 MB")
    return RunFile("reference", "reference.wav", "audio/wav", wav), said.strip()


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
    cloning = "reference_audio_base64" in body or "reference_text" in body
    voice = body.get("voice")
    if not cloning and (not isinstance(voice, str) or not voice):
        raise Invalid("voice must be a non-empty string")
    if body.get("response_format", "wav") != "wav":
        raise Invalid("only wav is supported")

    payload = {"input": text, "response_format": "wav"}
    files: tuple[RunFile, ...] = ()
    if cloning:
        # No voice is sent, so a model that cannot clone refuses the call instead of using a built-in one.
        clip, payload["reference_text"] = _reference(body)
        files = (clip,)
    else:
        payload["voice"] = voice
    if "speed" in body:
        speed = body["speed"]
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2:
            raise Invalid("speed must be a number between 0.5 and 2")
        payload["speed"] = speed

    model = body.get("model")
    name = model if isinstance(model, str) else None
    return await respond(request, "speech", RunRequest(ROUTE, name, json=payload, files=files))
