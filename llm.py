"""Call a chat model through OpenRouter.

Reads the key from OPENROUTER_API_KEY, then ANTHROPIC_API_KEY. The key stays
in the environment; this module never stores one.

Timeouts, dropped connections, rate limits (429, including Retry-After),
and 5xx responses are retried with exponential backoff. Any other 4xx
fails immediately.

Every prompt passed to chat() is appended to work/prompts.jsonl (or
PROMPT_LOG). The API key is never written there.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "deepseek/deepseek-chat"
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """The call failed and either cannot be retried or the retries ran out."""


class LLMTimeoutError(LLMError):
    """The request hit its timeout. Retried, then raised if every attempt times out."""

    kind = "timeout"
    retry_after: float | None = None


class _Retryable(LLMError):
    """Internal: a failure chat() may try again."""

    def __init__(self, message: str, *, kind: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None


def api_key() -> str:
    _load_dotenv()
    key = os.environ.get("OPENROUTER_API_KEY", "").strip() or os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise LLMError("Set OPENROUTER_API_KEY or ANTHROPIC_API_KEY.")
    return key


def backoff_delay(attempt: int, base: float = 0.5, cap: float = 8.0) -> float:
    """Delay after a failed attempt. attempt 0 waits `base`, then base*2, base*4, ..."""
    return min(cap, base * (2 ** attempt))


def parse_response(body: dict) -> LLMResponse:
    """Pull the assistant text and token counts out of an OpenRouter chat body."""
    if not isinstance(body, dict):
        raise LLMError(f"OpenRouter response was not a JSON object: {body!r}")
    if "error" in body and "choices" not in body:
        message = body["error"]
        if isinstance(message, dict):
            message = message.get("message", message)
        raise LLMError(f"OpenRouter error: {message}")

    try:
        choice = body["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"OpenRouter response had no assistant text: {body!r}") from exc

    text = _text(content)
    usage = body.get("usage") or {}
    return LLMResponse(
        text=text,
        model=str(body.get("model") or ""),
        finish_reason=choice.get("finish_reason"),
        prompt_tokens=_int_or_none(usage.get("prompt_tokens")),
        completion_tokens=_int_or_none(usage.get("completion_tokens")),
    )


def chat(
    prompt: str,
    *,
    model: str | None = None,
    timeout: float = 30.0,
    max_tokens: int = 1024,
    max_attempts: int = 4,
    base_delay: float = 0.5,
    url: str = API_URL,
    sleeper: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, int, LLMError, float | None], None] | None = None,
    system: str | None = None,
) -> LLMResponse:
    """Send one user message. Retry timeouts, rate limits, and dropped connections.

    The security-review system prompt is sent on every call unless `system` is
    set. Pass system="" to send none. on_retry(attempt, max_attempts, error,
    delay) runs after each failed try. delay is None when no attempts remain.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    key = api_key()
    chosen = model or os.environ.get("REVIEW_MODEL", "").strip() or DEFAULT_MODEL
    if system is None:
        from prompts import system_prompt
        system = system_prompt()
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {
        "model": chosen,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    log_prompt(prompt, chosen)

    last: LLMError | None = None
    for attempt in range(max_attempts):
        try:
            return _post(url, payload, key, timeout)
        except (LLMTimeoutError, _Retryable) as exc:
            last = exc
            delay = None if attempt == max_attempts - 1 else _delay_for(attempt, base_delay, exc)
            if on_retry is not None:
                on_retry(attempt, max_attempts, exc, delay)
            if delay is None:
                break
            sleeper(delay)

    assert last is not None
    if isinstance(last, LLMTimeoutError):
        raise LLMTimeoutError(f"timed out after {max_attempts} attempts") from last
    raise LLMError(f"OpenRouter failed after {max_attempts} attempts: {last}") from last


def prompt_log_path() -> Path:
    override = os.environ.get("PROMPT_LOG", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "work" / "prompts.jsonl"


def log_prompt(prompt: str, model: str) -> Path:
    """Append one prompt. One JSON object per line: time, model, prompt."""
    path = prompt_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "prompt": prompt,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def _post(url: str, payload: dict, key: str, timeout: float) -> LLMResponse:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_ssl_context()) as response:
            raw = response.read().decode()
    except (socket.timeout, TimeoutError) as exc:
        raise LLMTimeoutError("OpenRouter request timed out") from exc
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise _from_status(exc.code, detail, _retry_after(exc.headers)) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise LLMTimeoutError("OpenRouter request timed out") from exc
        if isinstance(exc.reason, ssl.SSLError):
            raise LLMError(f"OpenRouter TLS check failed: {exc.reason}") from exc
        raise _Retryable(f"connection dropped: {exc.reason}", kind="network") from exc
    except (ConnectionError, TimeoutError) as exc:
        if isinstance(exc, TimeoutError):
            raise LLMTimeoutError("OpenRouter request timed out") from exc
        raise _Retryable(f"connection dropped: {exc}", kind="network") from exc

    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError("OpenRouter returned non-JSON") from exc
    return parse_response(body)


def _ssl_context() -> ssl.SSLContext:
    """Verify the server cert, but skip OpenSSL's strict AKI check.

    Python 3.13+ turns on VERIFY_X509_STRICT. OpenRouter's chain then fails
    with "Missing Authority Key Identifier" even though the cert is trusted.
    """
    ctx = ssl.create_default_context()
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict:
        ctx.verify_flags &= ~strict
    return ctx


def _delay_for(attempt: int, base_delay: float, exc: LLMError) -> float:
    """Backoff, lengthened when a rate limit tells us how long to wait."""
    delay = backoff_delay(attempt, base_delay)
    hint = getattr(exc, "retry_after", None)
    if isinstance(hint, (int, float)) and hint >= 0:
        delay = min(8.0, max(delay, float(hint)))
    return delay


def _retry_after(headers: object) -> float | None:
    if headers is None or not hasattr(headers, "get"):
        return None
    raw = headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _from_status(status: int, detail: str, retry_after: float | None = None) -> LLMError:
    message = f"OpenRouter HTTP {status}: {detail[:300]}"
    if status == 429:
        return _Retryable(message, kind="rate_limit", retry_after=retry_after)
    if status in RETRYABLE_STATUS:
        return _Retryable(message, kind="server", retry_after=retry_after)
    return LLMError(message)


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text", "")))
        if parts:
            return "".join(parts)
    raise LLMError(f"assistant content was not text: {content!r}")


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) else None


def _load_dotenv() -> None:
    """Load .env without overriding variables already set in the process."""
    path = Path(__file__).resolve().parent / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip())


def main() -> None:
    import sys

    _load_dotenv()
    prompt = " ".join(sys.argv[1:]).strip() or "Reply with the single word: pong"
    print(chat(prompt).text)


if __name__ == "__main__":
    main()
