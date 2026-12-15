"""Chapter 0 (course setup): the single doorway to the model.

Every model call in the course goes through this module. Keeping client
creation and model selection in one place means:

- tests can swap in a fake client (set_client) and run offline;
- Chapter 3 can turn off SDK retries (max_retries=0) so Temporal owns them;
- no model name is ever hard-coded; each role reads it from the environment;
- Chapter 6: every model call gets a trace span (call_model) in one place;
- Chapter 7: every request is redacted here, the last stop before the network.
"""

from __future__ import annotations

import os
import sys
from typing import Any

from dotenv import load_dotenv

from reviewer import redact, telemetry

# Load .env once, at import. Real environment variables win over .env values,
# so CI or a shell export can always override the file.
load_dotenv()

# Each role the agent plays maps to the environment variable naming its model.
# Different roles can use different models (e.g. a cheaper planner).
ROLE_ENV_VARS = {
    "review": "REVIEW_MODEL",
    "planner": "PLANNER_MODEL",
    "verifier": "VERIFIER_MODEL",
}

# Test hook: when set, get_client() returns this instead of a real client.
_override_client: Any | None = None

# Chapter 3: Temporal activities set this to 0 so Temporal is the only retry
# layer. None keeps the SDK's own default.
_default_max_retries: int | None = None


def set_default_max_retries(max_retries: int | None) -> None:
    global _default_max_retries
    _default_max_retries = max_retries


def set_client(client: Any) -> None:
    """Make get_client() return `client` (used by tests with FakeClient)."""
    global _override_client
    _override_client = client


def reset_client() -> None:
    """Undo set_client() so get_client() builds real clients again."""
    global _override_client
    _override_client = None


def get_client(max_retries: int | None = None) -> Any:
    """Return an Anthropic client, or the test override if one is set.

    max_retries=None keeps the SDK's own default. Chapter 3 passes 0 because
    retrying in two layers (SDK and Temporal) multiplies attempts and hides
    failures from the workflow history.
    """
    if _override_client is not None:
        return _override_client

    # Imported here, not at module top, so tests never need the real SDK
    # to construct anything.
    import anthropic

    if max_retries is None:
        max_retries = _default_max_retries
    if max_retries is None:
        return anthropic.Anthropic()
    return anthropic.Anthropic(max_retries=max_retries)


def model(role: str) -> str:
    """Return the model name for `role` ("review", "planner" or "verifier")."""
    if role not in ROLE_ENV_VARS:
        known = ", ".join(sorted(ROLE_ENV_VARS))
        raise ValueError(f"Unknown model role {role!r}; expected one of: {known}")

    var = ROLE_ENV_VARS[role]
    value = os.environ.get(var, "").strip()
    if not value:
        raise RuntimeError(
            f"Environment variable {var} is not set. "
            f"Set it in .env (see .env.example) to choose the {role} model."
        )
    return value


def redact_request(request: dict) -> dict:
    """A copy with the system prompt, every message and every tool result redacted
    (Chapter 7). The caller's conversation keeps the real text; only this copy is sent."""
    r = redact.current()
    out = dict(request)
    if isinstance(out.get("system"), str):
        out["system"] = r.redact(out["system"], "text")
    out["messages"] = [{**m, "content": _redact_content(r, m["content"])} if m.get("role") == "user" else m
                       for m in request.get("messages", [])]
    return out


def _redact_content(r: "redact.Redactor", content: Any) -> Any:
    if isinstance(content, str):
        return r.redact(content, "text")
    blocks = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            block = {**block, "text": r.redact(block["text"], "text")}
        elif isinstance(block, dict) and block.get("type") == "tool_result" and isinstance(block.get("content"), str):
            block = {**block, "content": r.redact(block["content"], "auto")}  # code-aware for file listings
        blocks.append(block)
    return blocks


def count_tokens(client: Any, **request: Any) -> Any:
    return client.messages.count_tokens(**redact_request(request))


def call_model(client: Any, **request: Any) -> Any:
    """client.messages.create(**request), redacted, inside a span with model, tokens and stop reason."""
    request = redact_request(request)
    model_name = request.get("model", "")
    with telemetry.span(f"chat {model_name}", {"gen_ai.operation.name": "chat",
                                                "gen_ai.provider.name": "anthropic"}) as span:
        telemetry.record_content(span, "gen_ai.prompt", request.get("messages"))
        response = client.messages.create(**request)
        telemetry.record_model_call(span, model_name, response.usage, response.stop_reason)
        telemetry.record_content(span, "gen_ai.completion", response.content)
        return response


def require_api_key() -> None:
    """Exit with a clear message if ANTHROPIC_API_KEY is missing.

    Demos that call a real model call this first, so a missing key fails
    before any work starts instead of deep inside an SDK stack trace.
    """
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        sys.exit(
            "This demo calls a real model and needs ANTHROPIC_API_KEY.\n"
            "Copy .env.example to .env and fill in your key, then try again."
        )


def is_context_overflow(exc: BaseException) -> bool:
    """True if the API refused a request because the prompt was too long."""
    import anthropic

    text = str(exc).lower()
    return isinstance(exc, anthropic.BadRequestError) and (
        "too long" in text or "context window" in text or "context length" in text)


def forced_tool_call(role: str, system: str, messages: list[dict], tool: dict,
                     max_tokens: int = 8000) -> tuple[dict | None, int]:
    """One model call that must answer through `tool`. Returns (tool input or None, tokens).

    Forcing tool_choice is the cleanest way to get a structured answer, but
    some models refuse it (for example models whose thinking is always on).
    Then we ask once more with tool_choice "auto" and an explicit instruction.
    """
    import anthropic

    client = get_client()
    request = {"model": model(role), "max_tokens": max_tokens, "messages": messages, "tools": [tool]}
    try:
        response = call_model(
            client, **request, system=system, tool_choice={"type": "tool", "name": tool["name"]})
    except anthropic.BadRequestError as exc:
        if "tool_choice" not in str(exc):
            raise
        response = call_model(
            client, **request, system=f"{system}\n\nAnswer only by calling the {tool['name']} tool.",
            tool_choice={"type": "auto"})
    tokens = response.usage.input_tokens + response.usage.output_tokens
    for block in response.content:
        if block.type == "tool_use" and block.name == tool["name"]:
            return block.input, tokens
    return None, tokens
