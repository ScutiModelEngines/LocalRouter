"""Admin authentication and settings router."""

import asyncio
import json
import re

import httpx
from fastapi import APIRouter, Request

from ..auth import FailGuard, Sessions, SetupCode, require_admin
from ..core.errors import Conflict, Invalid, NotFound, Unauthorized
from ..store.db import WORKER_URL_PREFIX, Store

router = APIRouter(prefix="/admin")

_login_guard = FailGuard()
_setup_guard = FailGuard()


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


def _token_row(token) -> dict:
    return {"id": token.id, "name": token.name, "created_at": token.created_at, "last_used_at": token.last_used_at}


@router.get("/state")
async def state(request: Request) -> dict:
    store: Store = _services(request).store
    setup_needed = not await asyncio.to_thread(store.admin_password_set)
    return {"setup_needed": setup_needed}


@router.post("/setup")
async def setup(request: Request) -> dict:
    body = await _body(request)
    code = body.get("code")
    password = body.get("password")
    if not isinstance(code, str) or not code:
        raise Invalid("Missing setup code")
    if not isinstance(password, str) or len(password) < 8:
        raise Invalid("Password must be at least 8 characters")
    services = _services(request)
    store: Store = services.store
    setup_code: SetupCode = services.setup_code
    if await asyncio.to_thread(store.admin_password_set):
        raise Conflict("Admin password already set")
    _setup_guard.check()
    if not await asyncio.to_thread(setup_code.consume, code):
        _setup_guard.fail()
        raise Invalid("Wrong setup code")
    await asyncio.to_thread(store.set_admin_password, password)
    return {"session": services.sessions.create()}


@router.post("/login")
async def login(request: Request) -> dict:
    body = await _body(request)
    password = body.get("password")
    if not isinstance(password, str) or not password:
        raise Invalid("Missing password")
    store: Store = _services(request).store
    _login_guard.check()
    if not await asyncio.to_thread(store.check_admin_password, password):
        _login_guard.fail()
        raise Unauthorized("Wrong password")
    return {"session": _services(request).sessions.create()}


@router.post("/logout")
async def logout(request: Request, _: str = None) -> dict:
    session = await require_admin(request)
    _services(request).sessions.drop(session)
    return {"ok": True}


@router.get("/tokens")
async def list_tokens(request: Request) -> list[dict]:
    await require_admin(request)
    store: Store = _services(request).store
    tokens = await asyncio.to_thread(store.tokens)
    return [_token_row(token) for token in tokens]


@router.post("/tokens")
async def create_token(request: Request) -> dict:
    await require_admin(request)
    body = await _body(request)
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise Invalid("Missing token name")
    store: Store = _services(request).store
    token, plain = await asyncio.to_thread(store.create_token, name.strip())
    row = _token_row(token)
    row["token"] = plain
    return row


@router.delete("/tokens/{token_id}")
async def delete_token(request: Request, token_id: int) -> dict:
    await require_admin(request)
    store: Store = _services(request).store
    try:
        await asyncio.to_thread(store.delete_token, token_id)
    except NotFound:
        raise
    return {"ok": True}


@router.get("/settings")
async def get_settings(request: Request) -> dict:
    await require_admin(request)
    store: Store = _services(request).store
    ollama_url = await asyncio.to_thread(store.setting, "ollama_url", "")
    worker_urls = await asyncio.to_thread(store.settings_prefix, WORKER_URL_PREFIX)
    return {"ollama_url": ollama_url, **worker_urls}


def _worker_override(key: str, value: object) -> str:
    service = key.removeprefix(WORKER_URL_PREFIX)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", service):
        raise Invalid("Worker URL setting requires a valid service name")
    if not isinstance(value, str):
        raise Invalid(f"{key} must be a string")
    value = value.strip()
    if not value:
        return ""  # An empty override selects the default compose service address.
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise Invalid(f"{key} must be an HTTP or HTTPS base URL") from None
    if url.scheme not in ("http", "https") or not url.host or url.userinfo or "?" in value or "#" in value:
        raise Invalid(f"{key} must be an HTTP or HTTPS base URL without credentials, query or fragment")
    return value.rstrip("/")


@router.put("/settings")
async def put_settings(request: Request) -> dict:
    await require_admin(request)
    body = await _body(request)
    store: Store = _services(request).store
    settings: dict[str, str] = {}
    if "ollama_url" in body:
        url = body["ollama_url"]
        if not isinstance(url, str):
            raise Invalid("ollama_url must be a string")
        settings["ollama_url"] = url
    for key, value in body.items():
        if key.startswith(WORKER_URL_PREFIX):
            settings[key] = _worker_override(key, value)
    if settings:
        await asyncio.to_thread(store.set_settings, settings)
    return {"ok": True}
