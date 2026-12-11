"""Connections may only reach machines the owner runs, never a cloud provider."""

import ipaddress
from urllib.parse import urlsplit

LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".localhost", ".home.arpa")
REFUSED = "Connections may only point to a local or private-network address, not a cloud service"


def is_local_url(url: str) -> bool:
    """http(s) to a private IP, a single-label name (compose service) or a LAN suffix. No DNS lookups."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        pass
    if "." not in host:
        return host[0].isalpha()  # "134744072" or "0x08080808" are public addresses in disguise
    return host.endswith(LOCAL_SUFFIXES)
