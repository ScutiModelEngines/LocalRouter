"""Download progress: bytes of the running weight download, in memory.

Each download updates `snapshot()` which the admin page polls at `/admin/progress`.
`Progress` is not shared across replicas (unlike CNV's shared file), because LocalRouter
uses a single process per container."""

from __future__ import annotations

import threading
from typing import Any


class Progress:
    """Bytes of the running weight download."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"active": False, "label": None, "done": 0, "total": None}

    def start(self, label: str, total: int | None) -> None:
        with self._lock:
            self._state = {"active": True, "label": label, "done": 0, "total": total or None}

    def set(self, done: int, total: int | None = None) -> None:
        with self._lock:
            self._state = {**self._state, "done": done, **({"total": total} if total else {})}

    def finish(self) -> None:
        with self._lock:
            self._state = {**self._state, "active": False}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = self._state
        return {"active": bool(state["active"]), "label": state["label"], "done": state["done"], "total": state["total"]}