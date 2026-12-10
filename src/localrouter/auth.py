"""API authentication, admin sessions, and first-run setup interfaces."""

import secrets
import time

from fastapi import Request

from .core.errors import RouterError, Unauthorized
from .store.db import Store

SESSION_TTL = 12 * 3600  # seconds

_FAIL_WINDOW = 60.0  # seconds
_FAIL_LIMIT = 5


class FailGuard:
    """After 5 failures within a minute, refuse tries for a minute."""

    def __init__(self) -> None:
        self._fails: list[float] = []
        self._blocked_until = 0.0

    def check(self) -> None:
        now = time.monotonic()
        if now < self._blocked_until:
            raise RouterError(429, "too_many_requests", "Too many attempts; try again in a minute")
        self._fails = [t for t in self._fails if now - t < _FAIL_WINDOW]

    def fail(self) -> None:
        now = time.monotonic()
        self._fails.append(now)
        if len(self._fails) >= _FAIL_LIMIT:
            self._blocked_until = now + _FAIL_WINDOW
            self._fails.clear()


class Sessions:
    """In-memory admin sessions, valid for 12 hours."""

    def __init__(self) -> None:
        self._sessions: dict[str, float] = {}

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        self._sessions[token] = time.time() + SESSION_TTL
        return token

    def valid(self, token) -> bool:
        expires = self._sessions.get(token)
        if expires is None:
            return False
        if expires < time.time():
            del self._sessions[token]
            return False
        return True

    def drop(self, token) -> None:
        self._sessions.pop(token, None)


async def require_token(request: Request):
    """FastAPI dependency for /v1 routes: Bearer or x-api-key against stored API tokens."""
    plain = _bearer(request) or request.headers.get("x-api-key")
    if not plain:
        raise Unauthorized("Missing API token")
    store = request.app.state.services.store
    matched = await _to_thread(store.check_token, plain)
    if matched is None:
        raise Unauthorized("Unknown API token")
    return matched


async def require_admin(request: Request):
    """FastAPI dependency for /admin routes: Bearer session token."""
    session = _bearer(request)
    if not session or not request.app.state.services.sessions.valid(session):
        raise Unauthorized("Admin session required")
    return session


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


async def _to_thread(func, *args):
    import asyncio

    return await asyncio.to_thread(func, *args)


class SetupCode:
    """First-run code printed to the operator log; consumed by the setup page."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self.value: str | None = None if store.admin_password_set() else secrets.token_hex(4).upper()

    def consume(self, code) -> bool:
        if self.value is None or not secrets.compare_digest(str(code).strip().upper(), self.value):
            return False
        self.value = None
        return True
