"""Decision slot (TypeSafe Jev shape)."""

from fastapi import APIRouter, Request

from .run_common import respond_json

router = APIRouter()


@router.post("/v1/systemone")
async def systemone(request: Request):
    return await respond_json(request, "/v1/systemone", "decision")
