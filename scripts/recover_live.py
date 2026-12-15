"""Show llm.chat failing, then recovering, including one real OpenRouter call.

Run from the repo root:

    python scripts/recover_live.py

Part 1 stays on your machine. A local stand-in drops the connection, then
returns 429, and the client gives up. Part 2 does those same two failures,
then forwards the next attempt to OpenRouter with the key in .env.

The key is never printed.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import llm

UPSTREAM = "https://openrouter.ai/api/v1/chat/completions"
LABELS = {
    "network": "intermittent network",
    "rate_limit": "rate limit",
    "server": "server error",
    "timeout": "timeout",
}


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _read_body(handler: BaseHTTPRequestHandler) -> bytes:
    length = int(handler.headers.get("Content-Length", "0"))
    return handler.rfile.read(length)


def drop_connection(handler: BaseHTTPRequestHandler) -> None:
    _read_body(handler)
    try:
        handler.connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    handler.close_connection = True


def rate_limit(handler: BaseHTTPRequestHandler) -> None:
    _read_body(handler)
    body = json.dumps({"error": {"message": "Rate limit exceeded", "code": 429}}).encode()
    handler.send_response(429)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Retry-After", "1")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def forward(handler: BaseHTTPRequestHandler) -> None:
    payload = _read_body(handler)
    request = urllib.request.Request(
        UPSTREAM,
        data=payload,
        headers={
            "Authorization": handler.headers.get("Authorization", ""),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45, context=llm._ssl_context()) as response:
            raw, status = response.read(), response.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read(), exc.code
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def serve(actions: list) -> tuple[ThreadingHTTPServer, str]:
    pending = list(actions)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            pending.pop(0)(self)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/api/v1/chat/completions"


def report(attempt: int, total: int, exc: llm.LLMError, delay: float | None) -> None:
    kind = LABELS.get(getattr(exc, "kind", ""), "error")
    print(f"  attempt {attempt + 1}/{total}  FAILED  {kind}", flush=True)
    print(f"    {exc}", flush=True)
    if delay is None:
        print("    no attempts left", flush=True)
        return
    extra = ""
    hint = getattr(exc, "retry_after", None)
    if hint:
        extra = f" (rate limit asked for {hint:g}s)"
    print(f"    waiting {delay:.2f}s, then retrying{extra}", flush=True)


def run(title: str, actions: list, attempts: int) -> None:
    print(f"\n{title}", flush=True)
    server, url = serve(actions)
    try:
        result = llm.chat(
            "Reply with the single word: pong",
            url=url,
            max_tokens=64,
            max_attempts=attempts,
            base_delay=0.5,
            timeout=45,
            on_retry=report,
        )
    except llm.LLMError as exc:
        print(f"  ENDED IN ERROR: {exc}", flush=True)
        return
    finally:
        server.shutdown()
    print("  RECOVERED", flush=True)
    print(f"    reply: {result.text}", flush=True)
    print(f"    model: {result.model}", flush=True)
    print(f"    tokens in/out: {result.prompt_tokens}/{result.completion_tokens}", flush=True)


def main() -> None:
    load_env()
    print("Recovery demo. The key stays in .env and is not printed.", flush=True)
    run(
        "1. Gives up — connection drop, then a rate limit, and no attempts left",
        [drop_connection, rate_limit],
        attempts=2,
    )
    run(
        "2. Recovers — same two failures, then a live OpenRouter call",
        [drop_connection, rate_limit, forward],
        attempts=3,
    )


if __name__ == "__main__":
    main()
