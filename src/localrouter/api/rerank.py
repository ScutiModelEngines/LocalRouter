"""Rerank slot."""

from fastapi import APIRouter, Request

from .run_common import respond_json

router = APIRouter()


@router.post("/v1/rerank")
async def rerank(request: Request):
    return await respond_json(request, "/v1/rerank", "rerank")
