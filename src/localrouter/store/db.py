"""Synchronous persistence interface. Call it from a thread in async code."""

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from ..core.errors import Conflict, NotFound
from ..core.records import ApiToken, BackendRef, Connection, SlotConfig
from .secrets import SecretBox

TOKEN_PREFIX = "lr_"
WORKER_URL_PREFIX = "worker_url_"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS slots (
    name TEXT PRIMARY KEY,
    config TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    token TEXT
);
CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    last_used_at REAL
);
CREATE TABLE IF NOT EXISTS admin (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _hash_token(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1).hex()


class Store:
    """SQLite persistence. Methods are synchronous and thread safe; wrap calls in asyncio.to_thread."""

    def __init__(self, path: Path, box: SecretBox) -> None:
        self._path = Path(path)
        self._box = box
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def _execute(self, sql: str, parameters: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            rows = self._conn.execute(sql, parameters).fetchall()
            self._conn.commit()
            return rows

    # -- settings -----------------------------------------------------------

    def setting(self, key, default=None):
        rows = self._execute("SELECT value FROM settings WHERE key = ?", (key,))
        if not rows:
            return default
        try:
            return json.loads(rows[0]["value"])
        except (json.JSONDecodeError, TypeError):
            return rows[0]["value"]

    def settings_prefix(self, prefix: str) -> dict:
        rows = self._execute("SELECT key, value FROM settings WHERE substr(key, 1, ?) = ?", (len(prefix), prefix))
        result = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (json.JSONDecodeError, TypeError):
                result[row["key"]] = row["value"]
        return result

    def set_setting(self, key, value) -> None:
        self.set_settings({key: value})

    def set_settings(self, settings: dict) -> None:
        rows = [(key, json.dumps(value)) for key, value in settings.items()]
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                rows,
            )

    # -- slots --------------------------------------------------------------

    def slot(self, name) -> SlotConfig:
        rows = self._execute("SELECT config FROM slots WHERE name = ?", (name,))
        if not rows:
            return SlotConfig(name)
        return _slot_from(rows[0]["config"])

    def slots(self) -> dict[str, SlotConfig]:
        rows = self._execute("SELECT name, config FROM slots")
        return {row["name"]: _slot_from(row["config"]) for row in rows}

    def save_slot(self, config: SlotConfig) -> None:
        self._execute(
            "INSERT INTO slots (name, config) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET config = excluded.config",
            (config.name, json.dumps(_slot_dict(config))),
        )

    # -- connections --------------------------------------------------------

    def connections(self) -> list[Connection]:
        rows = self._execute("SELECT id, name, url, token FROM connections ORDER BY id")
        return [Connection(row["id"], row["name"], row["url"], _plain(row["token"], self._box)) for row in rows]

    def connection(self, id) -> Connection | None:
        rows = self._execute("SELECT id, name, url, token FROM connections WHERE id = ?", (id,))
        if not rows:
            return None
        row = rows[0]
        return Connection(row["id"], row["name"], row["url"], _plain(row["token"], self._box))

    def add_connection(self, name, url, token) -> Connection:
        with self._lock:
            if self._conn.execute("SELECT 1 FROM connections WHERE name = ?", (name,)).fetchone():
                raise Conflict(f"A connection named {name!r} already exists")
            cursor = self._conn.execute(
                "INSERT INTO connections (name, url, token) VALUES (?, ?, ?)",
                (name, url, _cipher(token, self._box)),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id, name, url, token FROM connections WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return Connection(row["id"], row["name"], row["url"], _plain(row["token"], self._box))

    def update_connection(self, id, name, url, token: str | None) -> Connection:
        """None keeps the stored token, '' removes it, a string replaces it."""
        with self._lock:
            row = self._conn.execute("SELECT id, token FROM connections WHERE id = ?", (id,)).fetchone()
            if row is None:
                raise NotFound(f"Connection {id} does not exist")
            duplicate = self._conn.execute(
                "SELECT 1 FROM connections WHERE name = ? AND id != ?", (name, id)
            ).fetchone()
            if duplicate:
                raise Conflict(f"A connection named {name!r} already exists")
            if token is None:
                stored = row["token"]
            elif token == "":
                stored = None
            else:
                stored = _cipher(token, self._box)
            self._conn.execute(
                "UPDATE connections SET name = ?, url = ?, token = ? WHERE id = ?", (name, url, stored, id)
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT id, name, url, token FROM connections WHERE id = ?", (id,)
            ).fetchone()
        return Connection(updated["id"], updated["name"], updated["url"], _plain(updated["token"], self._box))

    def delete_connection(self, id) -> None:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM connections WHERE id = ?", (id,))
            self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFound(f"Connection {id} does not exist")

    # -- API tokens ---------------------------------------------------------

    def create_token(self, name) -> tuple[ApiToken, str]:
        plain = TOKEN_PREFIX + secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO api_tokens (name, token_hash, created_at) VALUES (?, ?, ?)",
                (name, _hash_token(plain), now),
            )
            self._conn.commit()
            token_id = cursor.lastrowid
        return ApiToken(token_id, name, now, None), plain

    def tokens(self) -> list[ApiToken]:
        rows = self._execute("SELECT id, name, created_at, last_used_at FROM api_tokens ORDER BY id")
        return [ApiToken(row["id"], row["name"], row["created_at"], row["last_used_at"]) for row in rows]

    def delete_token(self, id) -> None:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM api_tokens WHERE id = ?", (id,))
            self._conn.commit()
        if cursor.rowcount == 0:
            raise NotFound(f"Token {id} does not exist")

    def check_token(self, plain) -> ApiToken | None:
        digest = _hash_token(plain)
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, created_at, last_used_at FROM api_tokens WHERE token_hash = ?", (digest,)
            ).fetchone()
            if row is None:
                return None
            self._conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (now, row["id"]))
            self._conn.commit()
        return ApiToken(row["id"], row["name"], row["created_at"], now)

    # -- admin password -----------------------------------------------------

    def admin_password_set(self) -> bool:
        rows = self._execute("SELECT value FROM admin WHERE key = 'password'")
        return bool(rows)

    def set_admin_password(self, password) -> None:
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters")
        salt = secrets.token_bytes(16)
        stored = json.dumps({"salt": salt.hex(), "hash": _hash_password(password, salt)})
        with self._lock:
            self._conn.execute(
                "INSERT INTO admin (key, value) VALUES ('password', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (stored,),
            )
            self._conn.commit()

    def check_admin_password(self, password) -> bool:
        rows = self._execute("SELECT value FROM admin WHERE key = 'password'")
        if not rows:
            return False
        stored = json.loads(rows[0]["value"])
        candidate = _hash_password(password, bytes.fromhex(stored["salt"]))
        return secrets.compare_digest(candidate, stored["hash"])


def _cipher(token: str | None, box: SecretBox) -> str | None:
    return None if token is None or token == "" else box.encrypt(token)


def _plain(blob: str | None, box: SecretBox) -> str | None:
    return None if blob is None else box.decrypt(blob)


def _slot_from(text: str) -> SlotConfig:
    data = json.loads(text)
    data["backends"] = tuple(BackendRef(**ref) for ref in data["backends"])
    return SlotConfig(**data)


def _slot_dict(config: SlotConfig) -> dict:
    return {
        "name": config.name,
        "model": config.model,
        "quant": config.quant,
        "engine": config.engine,
        "backends": [
            {"kind": ref.kind, "connection_id": ref.connection_id, "remote_model": ref.remote_model}
            for ref in config.backends
        ],
    }
