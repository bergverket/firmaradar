"""Small HTTP helpers on top of urllib (no third-party dependencies)."""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

USER_AGENT = os.environ.get(
    "FIRMARADAR_USER_AGENT",
    f"firmaradar/{__version__} (+https://github.com/bergverket/firmaradar)",
)
TIMEOUT = 10
NETWORK_ERRORS = (urllib.error.URLError, socket.timeout, ConnectionError, OSError, ValueError)


def fetch_json(url: str, timeout: float = 30) -> dict | list:
    """GET a URL and decode JSON. Raises on network/HTTP errors."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


@dataclass
class Page:
    ok: bool
    url: str = ""
    https: bool = False
    html: str = ""
    headers: str = ""
    seconds: float = 0.0
    error: str = ""


def fetch_page(address: str, timeout: float = TIMEOUT, max_bytes: int = 600_000) -> Page:
    """Fetch a web page. Tries https first, then http. Never raises."""
    address = address.strip().rstrip("/")
    for prefix in ("https://", "http://"):
        if address.lower().startswith(prefix):
            address = address[len(prefix):]
    last_error = ""
    for scheme in ("https://", "http://"):
        url = scheme + address
        start = time.monotonic()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(max_bytes).decode("utf-8", errors="replace")
                final = r.geturl()
                headers = "\n".join(f"{k}: {v}" for k, v in r.headers.items())
            return Page(True, final, final.startswith("https://"), body, headers, time.monotonic() - start)
        except NETWORK_ERRORS as ex:
            last_error = str(getattr(ex, "reason", ex))[:120]
    return Page(False, error=last_error)
