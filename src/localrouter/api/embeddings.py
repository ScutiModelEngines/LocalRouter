"""Embedding slot (OpenAI shape)."""

from fastapi import APIRouter, Request

from .run_common import respond_json

router = APIRouter()


@router.post("/v1/embeddings")
async def embeddings(request: Request):
    return await respond_json(request, "/v1/embeddings", "embedding")
