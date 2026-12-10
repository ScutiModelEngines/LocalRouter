"""Encryption interface for stored connection tokens."""

import os
import subprocess
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_MAGIC = "lrbox1:"  # version marker so the format can change later


def _owner_only(path: Path) -> None:
    if os.name == "nt":
        # Drop inherited ACLs, keep only the current user.
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{os.environ.get('USERNAME')}:F"],
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        os.chmod(path, 0o600)


class SecretBox:
    """Fernet encryption backed by a key file created once in the data folder."""

    def __init__(self, key_path: Path) -> None:
        self._key_path = Path(key_path)
        self._fernet: Fernet | None = None

    def _key(self) -> Fernet:
        if self._fernet is None:
            try:
                key = self._key_path.read_bytes().strip()
            except FileNotFoundError:
                key = Fernet.generate_key()
                self._key_path.parent.mkdir(parents=True, exist_ok=True)
                self._key_path.write_bytes(key)
                _owner_only(self._key_path)
            self._fernet = Fernet(key)
        return self._fernet

    def encrypt(self, text: str) -> str:
        return _MAGIC + self._key().encrypt(text.encode("utf-8")).decode("ascii")

    def decrypt(self, blob: str) -> str:
        if not blob.startswith(_MAGIC):
            raise ValueError("Not a SecretBox blob")
        try:
            return self._key().decrypt(blob[len(_MAGIC):].encode("ascii")).decode("utf-8")
        except InvalidToken:
            raise ValueError("Connection key does not match this secret") from None
