"""Chapter 9, Topic 82: the one HTTP call the CI adapters make, so tests can replace it.

Standard library only (urllib). Every adapter function takes `send=request`;
tests pass a fake that records calls and returns canned JSON.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str, body: str):
        super().__init__(f"HTTP {status} from {url}: {body[:300]}")
        self.status = status


def request(method: str, url: str, headers: dict | None = None, body: object = None,
            proxy: str | None = None) -> object:
    """Send JSON, return parsed JSON (or None for an empty body). Raises HttpError on 4xx/5xx."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "User-Agent": "agentic-reviewer",
        **({"Content-Type": "application/json"} if data is not None else {}), **(headers or {})})
    handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})]
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=30) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as exc:
        raise HttpError(exc.code, url, exc.read().decode(errors="replace")) from None
    return json.loads(text) if text.strip() else None
