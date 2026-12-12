"""Admin slots, connections, and engines router."""

import asyncio
import json

from fastapi import APIRouter, Request

from ..auth import require_admin
from ..core.errors import Conflict, Invalid, NotFound
from ..core.local_url import REFUSED, is_local_url
from ..core.records import SLOTS, BackendRef, SlotConfig
from ..routing.slots import SlotService

router = APIRouter(prefix="/admin")


def _services(request: Request):
    return request.app.state.services


async def _body(request: Request) -> dict:
    raw = await request.body()
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise Invalid("Body must be a JSON object") from None
    if not isinstance(body, dict):
        raise Invalid("Body must be a JSON object")
    return body


def _slot_row(config: SlotConfig, active: bool) -> dict:
    return {
        "name": config.name,
        "model": config.model,
        "quant": config.quant,
        "engine": config.engine,
        "backends": [
            {"kind": ref.kind, "connection_id": ref.connection_id, "remote_model": ref.remote_model}
            for ref in config.backends
        ],
        "active": active,
    }


def _connection_row(connection) -> dict:
    return {
        "id": connection.id,
        "name": connection.name,
        "url": connection.url,
        "has_token": bool(connection.token),
    }


def _parse_backends(raw) -> tuple[BackendRef, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise Invalid("backends must be a list")
    backends: list[BackendRef] = []
    for item in raw:
        if not isinstance(item, dict):
            raise Invalid("Each backend must be an object")
        kind = item.get("kind")
        if kind not in ("local", "connection"):
            raise Invalid("A backend kind must be 'local' or 'connection'")
        connection_id = item.get("connection_id")
        if kind == "connection":
            if not isinstance(connection_id, int):
                raise Invalid("A connection backend needs a connection id")
        else:
            connection_id = None
        remote_model = item.get("remote_model") or ""
        if not isinstance(remote_model, str):
            raise Invalid("remote_model must be a string")
        backends.append(BackendRef(kind, connection_id, remote_model))
    return tuple(backends)


@router.get("/slots")
async def list_slots(request: Request) -> list[dict]:
    await require_admin(request)
    services = _services(request)
    slots: SlotService = services.slots
    saved = await asyncio.to_thread(services.store.slots)
    active = slots.snapshot()
    rows = []
    for name in SLOTS:
        config = saved.get(name) or SlotConfig(name)
        rows.append(_slot_row(config, name in active))
    return rows


@router.put("/slots/{slot}")
async def put_slot(request: Request, slot: str) -> dict:
    await require_admin(request)
    services = _services(request)
    body = await _body(request)

    model = body.get("model")
    if model is not None and not isinstance(model, str):
        raise Invalid("model must be a string")
    quant = body.get("quant")
    if quant is not None and not isinstance(quant, str):
        raise Invalid("quant must be a string")
    engine = body.get("engine")
    if engine is not None and not isinstance(engine, str):
        raise Invalid("engine must be a string")

    config = SlotConfig(
        name=slot,
        model=model,
        quant=quant,
        engine=engine,
        backends=_parse_backends(body.get("backends")),
    )
    saved = await services.slots.set(config)
    return _slot_row(saved, True)


@router.delete("/slots/{slot}")
async def delete_slot(request: Request, slot: str) -> dict:
    await require_admin(request)
    services = _services(request)
    await services.slots.clear(slot)
    return {"ok": True}


@router.get("/connections")
async def list_connections(request: Request) -> list[dict]:
    await require_admin(request)
    connections = await asyncio.to_thread(_services(request).store.connections)
    return [_connection_row(connection) for connection in connections]


@router.post("/connections")
async def create_connection(request: Request) -> dict:
    await require_admin(request)
    body = await _body(request)
    name = body.get("name")
    url = body.get("url")
    token = body.get("token")
    if not isinstance(name, str) or not name.strip():
        raise Invalid("Missing connection name")
    if not isinstance(url, str) or not url.strip():
        raise Invalid("Missing connection url")
    if not is_local_url(url.strip()):
        raise Invalid(REFUSED)
    if token is not None and not isinstance(token, str):
        raise Invalid("token must be a string")
    store = _services(request).store
    connection = await asyncio.to_thread(store.add_connection, name.strip(), url.strip(), token or None)
    return _connection_row(connection)


@router.put("/connections/{connection_id}")
async def update_connection(request: Request, connection_id: int) -> dict:
    await require_admin(request)
    body = await _body(request)
    name = body.get("name")
    url = body.get("url")
    token = body.get("token")
    if not isinstance(name, str) or not name.strip():
        raise Invalid("Missing connection name")
    if not isinstance(url, str) or not url.strip():
        raise Invalid("Missing connection url")
    if not is_local_url(url.strip()):
        raise Invalid(REFUSED)
    if token is not None and not isinstance(token, str):
        raise Invalid("token must be a string")
    store = _services(request).store
    connection = await asyncio.to_thread(
        store.update_connection, connection_id, name.strip(), url.strip(), token)
    return _connection_row(connection)


@router.delete("/connections/{connection_id}")
async def delete_connection(request: Request, connection_id: int) -> dict:
    await require_admin(request)
    services = _services(request)
    saved = await asyncio.to_thread(services.store.slots)
    for config in saved.values():
        for ref in config.backends:
            if ref.kind == "connection" and ref.connection_id == connection_id:
                raise Conflict(f"Slot {config.name!r} uses this connection; clear the slot first")
    await asyncio.to_thread(services.store.delete_connection, connection_id)
    return {"ok": True}


@router.get("/engines")
async def list_engines(request: Request) -> list[dict]:
    await require_admin(request)
    services = _services(request)
    rows = []
    for name, engine in services.engines.items():
        row: dict = {"name": name, "healthy": False}
        if hasattr(engine, "statuses"):
            try:
                workers = await engine.statuses()
                row["healthy"] = all(status["healthy"] for status in workers)
                row["workers"] = workers
            except Exception:  # noqa: BLE001 - a broken engine reports as unhealthy
                pass
        else:
            try:
                row["healthy"] = await engine.health()
            except Exception:  # noqa: BLE001 - a broken engine reports as unhealthy
                pass
        rows.append(row)
    return rows
