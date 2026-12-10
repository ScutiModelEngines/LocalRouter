"""OpenAI-compatible image generation through the image slot."""

from fastapi import APIRouter, Request

from ..auth import require_token
from ..core.errors import Invalid
from .run_common import respond_json

router = APIRouter()
ROUTE = "/v1/images/generations"
SLOT = "image"


@router.post(ROUTE)
async def images_generations(request: Request):
    await require_token(request)
    try:
        body = await request.json()
    except ValueError as error:
        raise Invalid("The request body must be a JSON object") from error
    if not isinstance(body, dict):
        raise Invalid("The request body must be a JSON object")

    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not 1 <= len(prompt) <= 1000:
        raise Invalid("prompt must be a string with 1 to 1000 characters")
    n = body.get("n", 1)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 4:
        raise Invalid("n must be an integer between 1 and 4")
    if body.get("response_format", "b64_json") != "b64_json":
        raise Invalid('response_format must be "b64_json"; "url" is not served, the router returns base64 data')
    size = body.get("size")
    if size is not None and (not isinstance(size, str) or not size):
        raise Invalid("size must be a non-empty string like 256x256")

    return await respond_json(request, ROUTE, SLOT)
