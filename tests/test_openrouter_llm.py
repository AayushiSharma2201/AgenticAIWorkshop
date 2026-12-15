"""llm.py: parse OpenRouter responses, and retry timeouts with backoff."""

import json
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import llm


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def _json_response(handler: BaseHTTPRequestHandler, status: int, body: dict) -> None:
    raw = json.dumps(body).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _ok_body(text: str = "pong") -> dict:
    return {
        "model": "anthropic/claude-haiku-4.5",
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1},
    }


def serve(behaviors):
    pending = list(behaviors)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            self.server.seen_auth.append(self.headers.get("Authorization"))  # type: ignore[attr-defined]
            self.server.seen_body.append(json.loads(raw.decode()))  # type: ignore[attr-defined]
            pending.pop(0)(self)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen_auth = []  # type: ignore[attr-defined]
    server.seen_body = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/api/v1/chat/completions"
    return server, url


def test_parse_response_reads_text_and_usage():
    parsed = llm.parse_response(_ok_body("Noted."))
    assert parsed.text == "Noted."
    assert parsed.model == "anthropic/claude-haiku-4.5"
    assert parsed.finish_reason == "stop"
    assert parsed.prompt_tokens == 3
    assert parsed.completion_tokens == 1


def test_parse_response_joins_text_parts():
    body = _ok_body()
    body["choices"][0]["message"]["content"] = [
        {"type": "text", "text": "SEC-"},
        {"type": "text", "text": "4471"},
    ]
    assert llm.parse_response(body).text == "SEC-4471"


def test_parse_response_rejects_an_error_object():
    with pytest.raises(llm.LLMError, match="nope"):
        llm.parse_response({"error": {"message": "nope"}})


def test_chat_parses_a_successful_call(key):
    server, url = serve([lambda h: _json_response(h, 200, _ok_body("Noted."))])
    try:
        result = llm.chat("hi", url=url, sleeper=lambda _seconds: None)
    finally:
        server.shutdown()
    assert result.text == "Noted."
    assert server.seen_auth == ["Bearer test-key"]
    assert server.seen_body[0]["max_tokens"] == 1024
    assert server.seen_body[0]["messages"] == [{"role": "user", "content": "hi"}]


def test_timeout_is_retried_then_succeeds(key):
    def stall(handler):
        time.sleep(1.0)
        _json_response(handler, 200, _ok_body("late"))

    server, url = serve([stall, lambda h: _json_response(h, 200, _ok_body("pong"))])
    delays = []
    try:
        result = llm.chat("hi", url=url, timeout=0.2, max_attempts=3, sleeper=delays.append)
    finally:
        server.shutdown()
    assert result.text == "pong"
    assert delays == [0.5]


def test_server_error_uses_exponential_backoff(key):
    server, url = serve([
        lambda h: _json_response(h, 503, {"error": {"message": "busy"}}),
        lambda h: _json_response(h, 503, {"error": {"message": "busy"}}),
        lambda h: _json_response(h, 200, _ok_body("ok")),
    ])
    delays = []
    try:
        result = llm.chat("hi", url=url, base_delay=0.25, sleeper=delays.append)
    finally:
        server.shutdown()
    assert result.text == "ok"
    assert delays == [0.25, 0.5]


def test_rate_limit_waits_for_retry_after(key):
    def limited(handler):
        body = json.dumps({"error": {"message": "Rate limit exceeded"}}).encode()
        handler.send_response(429)
        handler.send_header("Retry-After", "1.5")
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    server, url = serve([limited, lambda h: _json_response(h, 200, _ok_body("ok"))])
    seen = []
    try:
        result = llm.chat(
            "hi", url=url, base_delay=0.5, sleeper=lambda _seconds: None,
            on_retry=lambda attempt, total, exc, delay: seen.append((attempt, total, exc.kind, delay)),
        )
    finally:
        server.shutdown()
    assert result.text == "ok"
    assert seen == [(0, 4, "rate_limit", 1.5)]


def test_dropped_connection_is_retried(key):
    def drop(handler):
        # The test server already read the body. Closing here is the drop.
        handler.connection.close()

    server, url = serve([drop, lambda h: _json_response(h, 200, _ok_body("back"))])
    kinds = []
    try:
        result = llm.chat(
            "hi", url=url, timeout=2, sleeper=lambda _seconds: None,
            on_retry=lambda _attempt, _total, exc, _delay: kinds.append(exc.kind),
        )
    finally:
        server.shutdown()
    assert result.text == "back"
    assert kinds == ["network"]


def test_auth_failure_is_not_retried(key):
    calls = {"n": 0}

    def denied(handler):
        calls["n"] += 1
        _json_response(handler, 401, {"error": {"message": "bad key"}})

    server, url = serve([denied, denied])
    delays = []
    try:
        with pytest.raises(llm.LLMError, match="401"):
            llm.chat("hi", url=url, sleeper=delays.append)
    finally:
        server.shutdown()
    assert calls["n"] == 1
    assert delays == []


def test_timeouts_exhausted_raise_timeout_error(key):
    def stall(handler):
        time.sleep(1.0)
        _json_response(handler, 200, _ok_body("too late"))

    server, url = serve([stall, stall])
    try:
        with pytest.raises(llm.LLMTimeoutError, match="timed out after 2 attempts"):
            llm.chat("hi", url=url, timeout=0.2, max_attempts=2, sleeper=lambda _seconds: None)
    finally:
        server.shutdown()


def test_ssl_context_still_verifies_certificates():
    ctx = llm._ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        assert ctx.verify_flags & ssl.VERIFY_X509_STRICT == 0


def test_chat_logs_every_prompt(tmp_path, monkeypatch, key):
    monkeypatch.setenv("PROMPT_LOG", str(tmp_path / "prompts.jsonl"))

    def fake_post(url, payload, api_key, timeout):
        return llm.LLMResponse("pong", payload["model"], "stop", 1, 1)

    monkeypatch.setattr(llm, "_post", fake_post)
    llm.chat("first prompt", model="anthropic/claude-haiku-4.5")
    llm.chat("second prompt", model="anthropic/claude-haiku-4.5")
    lines = (tmp_path / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["prompt"] for line in lines] == ["first prompt", "second prompt"]
    assert "test-key" not in (tmp_path / "prompts.jsonl").read_text(encoding="utf-8")


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(llm.LLMError, match="OPENROUTER_API_KEY"):
        llm.chat("hi", url="http://127.0.0.1:9")
