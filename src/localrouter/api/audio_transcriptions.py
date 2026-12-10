"""OpenAI-compatible transcription uploads."""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from ..auth import require_token
from ..core.errors import Invalid, RouterError
from ..core.run import RunFile, RunRequest
from .chat_completions import error_body
from .run_common import respond

router = APIRouter()
ROUTE = "/v1/audio/transcriptions"
MAX_UPLOAD = 100 * 1024 * 1024
MAX_BODY = MAX_UPLOAD + 1024 * 1024  # Allow for multipart headers and text fields.


class _UploadTooLarge(MultiPartException):
    """Stop multipart parsing so Starlette can close partially written files."""


async def _bounded_body(request: Request) -> AsyncIterator[bytes]:
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                raise _UploadTooLarge("Audio upload exceeds 100 MB")
            yield chunk
    except ClientDisconnect as error:
        raise MultiPartException("Audio upload was interrupted") from error


async def _read_upload(request: Request) -> RunRequest:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise Invalid("Transcriptions require multipart/form-data")
    parser = MultiPartParser(request.headers, _bounded_body(request), max_files=1, max_fields=5)
    try:
        form = await parser.parse()
    except _UploadTooLarge as error:
        raise RouterError(413, "upload_too_large", str(error)) from error
    except (MultiPartException, MultipartParseError) as error:
        raise Invalid("Invalid transcription multipart upload") from error

    try:
        model = form.get("model")
        model = model.strip() if isinstance(model, str) and model.strip() else None  # none means the active model
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise Invalid("Transcriptions require a file upload")

        fields = {"response_format": "json"}
        for key in ("language", "prompt", "response_format", "temperature"):
            value = form.get(key)
            if isinstance(value, str):
                fields[key] = value
        if fields["response_format"] not in ("json", "text", "verbose_json"):
            raise Invalid("response_format must be json, text or verbose_json")
        if "temperature" in fields:
            try:
                temperature = float(fields["temperature"])
            except ValueError:
                raise Invalid("temperature must be a number between 0 and 1") from None
            if not 0 <= temperature <= 1:
                raise Invalid("temperature must be a number between 0 and 1")

        if file.size is not None and file.size > MAX_UPLOAD:
            raise RouterError(413, "upload_too_large", "Audio upload exceeds 100 MB")
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise RouterError(413, "upload_too_large", "Audio upload exceeds 100 MB")
        upload = RunFile("file", file.filename or "", file.content_type or "application/octet-stream", data)
        return RunRequest(ROUTE, model, form=fields, files=(upload,))
    finally:
        await form.close()


@router.post(ROUTE)
async def transcriptions(request: Request) -> Response:
    try:
        # Authenticate before reading a large upload; respond rechecks before dispatch.
        await require_token(request)
        payload = await _read_upload(request)
        return await respond(request, "transcription", payload)
    except RouterError as error:
        return JSONResponse(status_code=error.status, content=error_body(error))
