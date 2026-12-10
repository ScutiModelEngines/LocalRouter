"""Multipart image uploads for OCR."""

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
ROUTE = "/v1/ocr"
MAX_UPLOAD = 20 * 1024 * 1024
MAX_BODY = MAX_UPLOAD + 1024 * 1024  # Allow for multipart headers and model field.
UPLOAD_TOO_LARGE = "Image upload exceeds 20 MB"


class _UploadTooLarge(MultiPartException):
    """Stop multipart parsing so Starlette can close partially written files."""


async def _bounded_body(request: Request) -> AsyncIterator[bytes]:
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                raise _UploadTooLarge(UPLOAD_TOO_LARGE)
            yield chunk
    except ClientDisconnect as error:
        raise MultiPartException("Image upload was interrupted") from error


async def _read_upload(request: Request) -> RunRequest:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise Invalid("OCR requires multipart/form-data")
    parser = MultiPartParser(request.headers, _bounded_body(request), max_files=1, max_fields=1)
    try:
        form = await parser.parse()
    except _UploadTooLarge as error:
        raise RouterError(413, "upload_too_large", UPLOAD_TOO_LARGE) from error
    except (MultiPartException, MultipartParseError) as error:
        raise Invalid("Invalid OCR multipart upload") from error

    try:
        model = form.get("model")
        model = model.strip() if isinstance(model, str) else None
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise Invalid("OCR requires a file upload")
        if file.size is not None and file.size > MAX_UPLOAD:
            raise RouterError(413, "upload_too_large", UPLOAD_TOO_LARGE)
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise RouterError(413, "upload_too_large", UPLOAD_TOO_LARGE)
        upload = RunFile("file", file.filename or "", file.content_type or "application/octet-stream", data)
        return RunRequest(ROUTE, model or None, files=(upload,))
    finally:
        await form.close()


@router.post(ROUTE)
async def ocr(request: Request) -> Response:
    try:
        await require_token(request)
        return await respond(request, "ocr", await _read_upload(request))
    except RouterError as error:
        return JSONResponse(status_code=error.status, content=error_body(error))
