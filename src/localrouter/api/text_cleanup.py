"""Text cleanup slot (speech-to-text transcript normalizer)."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..core.errors import Invalid
from ..core.run import RunRequest
from .chat_completions import error_body
from .run_common import respond

router = APIRouter()

STYLINGS = ("casual", "semi-casual", "semi-formal", "formal")
STRUCTURES = ("prose", "lists")
CONTEXTS = ("general", "email")
TEXT_LIMIT = 6000  # shortcut: no chunking like the old service; 4096-token context, split longer text at sentence ends in the caller


@router.post("/v1/text/cleanup")
async def text_cleanup(request: Request):
    """Validate the body, then pass it through to the cleanup slot."""
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        error = Invalid("The request body must be a JSON object")
        return JSONResponse(status_code=error.status, content=error_body(error))

    text = body.get("text")
    if not isinstance(text, str) or not text:
        error = Invalid("text is required and must be a non-empty string")
        return JSONResponse(status_code=error.status, content=error_body(error))
    if len(text) > TEXT_LIMIT:
        error = Invalid(f"text must be at most {TEXT_LIMIT} characters")
        return JSONResponse(status_code=error.status, content=error_body(error))
    if any(char.isalpha() and ord(char) > 127 for char in text):
        error = Invalid("Only English text is supported")
        return JSONResponse(status_code=error.status, content=error_body(error))

    styling = body.get("styling", "casual")
    if styling not in STYLINGS:
        error = Invalid(f"styling must be one of {', '.join(STYLINGS)}")
        return JSONResponse(status_code=error.status, content=error_body(error))

    structure = body.get("structure", "prose")
    if structure not in STRUCTURES:
        error = Invalid(f"structure must be one of {', '.join(STRUCTURES)}")
        return JSONResponse(status_code=error.status, content=error_body(error))

    context = body.get("context", "general")
    if context not in CONTEXTS:
        error = Invalid(f"context must be one of {', '.join(CONTEXTS)}")
        return JSONResponse(status_code=error.status, content=error_body(error))

    # Strip fields the runner does not need; model stays for slot resolution.
    model = body.pop("model", None)
    body.pop("styling", None)
    body.pop("structure", None)
    body.pop("context", None)
    # The runner rebuilds the prompt from the original values, so put them back
    # in the json payload it will see.
    run_json = {"text": text, "styling": styling, "structure": structure, "context": context}
    return await respond(request, "cleanup", RunRequest(
        "/v1/text/cleanup", model if isinstance(model, str) else None, json=run_json))