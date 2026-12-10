"""Public model listing router."""

from fastapi import APIRouter, Request

from ..auth import require_token
from ..core.records import SLOTS

router = APIRouter(prefix="/v1")


@router.get("/models")
async def list_models(request: Request) -> dict:
    """OpenAI list shape: one item per filled slot, `id` = the active model, `slot` = the slot."""
    await require_token(request)
    services = request.app.state.services
    active = services.slots.snapshot()

    created = 0
    data = []
    for name in SLOTS:
        config = active.get(name)
        if config is None or config.model is None:
            continue
        created += 1
        data.append({
            "id": config.model,
            "object": "model",
            "created": created,
            "owned_by": "localrouter",
            "slot": name,
        })

    return {"object": "list", "data": data}
