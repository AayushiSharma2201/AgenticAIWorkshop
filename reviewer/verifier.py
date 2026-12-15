"""Chapter 2, Topic 18: an independent verifier that tries to refute each finding.

Independence is the point. The verifier gets ONLY the claim and the code
around it at the reviewed commit: no specialist reasoning, no tools, no
conversation. Reasoning attached to a claim tends to get rubber-stamped
(include_reasoning=True exists only so a demo can show that).
"""

from __future__ import annotations

import json
from pathlib import Path

from reviewer import injection, llm
from reviewer.prompts import VERIFIER_SYSTEM
from reviewer.tools import make_reader

THRESHOLD = 0.6
CONTEXT_LINES = 30
BLOCKING = {"high", "critical"}
# What the verifier may see of a finding. Not the specialist's confidence or
# recommendation: those are opinions, and opinions anchor.
SENT_FIELDS = ("file", "line", "severity", "category", "title", "evidence", "cwe")

VERDICT_TOOL = {
    "name": "submit_verdict",
    "description": "Give your verdict on the claim.",
    "input_schema": {"type": "object", "properties": {
        "verdict": {"type": "string", "enum": ["confirmed", "rejected", "uncertain"]},
        "reason": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1}},
        "required": ["verdict", "reason", "confidence"]},
}


def code_window(finding: dict, commit: str, repo: Path | None = None) -> str | None:
    text = make_reader(commit, repo)(str(finding.get("file", "")))
    if text is None:
        return None
    lines = text.splitlines()
    line = int(finding.get("line") or 1)
    start, end = max(1, line - CONTEXT_LINES), min(len(lines), line + CONTEXT_LINES)
    body = "\n".join(f"{n:>4}  {lines[n - 1]}" for n in range(start, end + 1))
    return f"{finding['file']} lines {start}-{end} at the reviewed commit\n{body}"


def ask_verifier(claim: str, code: str | None, reasoning: str | None = None) -> dict:
    """One forced verdict call. Anything malformed becomes "uncertain"."""
    parts = [f"<claim>\n{claim}\n</claim>"]
    if reasoning:
        parts.append(f"<reviewer_reasoning>\n{reasoning}\n</reviewer_reasoning>")
    code = code or "(no code could be located for this claim)"
    parts.append(injection.wrap(code, "code", f"<code>\n{code}\n</code>"))
    answer, tokens = llm.forced_tool_call("verifier", VERIFIER_SYSTEM + injection.rule(),
                                          [{"role": "user", "content": "\n\n".join(parts)}],
                                          VERDICT_TOOL, max_tokens=4000)
    answer = answer if isinstance(answer, dict) else {}
    verdict, confidence = answer.get("verdict"), answer.get("confidence")
    if verdict not in ("confirmed", "rejected", "uncertain") or \
            not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        return {"verdict": "uncertain", "reason": "verifier gave no valid verdict",
                "confidence": 0.0, "tokens": tokens}
    return {"verdict": verdict, "reason": str(answer.get("reason", "")),
            "confidence": float(confidence), "tokens": tokens}


def check(finding: dict, commit: str, repo: Path | None = None,
          include_reasoning: bool = False) -> dict:
    claim = json.dumps({k: finding.get(k) for k in SENT_FIELDS}, indent=2)
    reasoning = finding.get("reasoning") if include_reasoning else None
    return ask_verifier(claim, code_window(finding, commit, repo), reasoning)


def verify(findings: list[dict], commit: str, repo: Path | None = None,
           threshold: float = THRESHOLD, include_reasoning: bool = False,
           max_tokens: int | None = None) -> tuple[list, list, list]:
    """Return (confirmed, needs_human, rejected), each finding with its "verification"."""
    confirmed, needs_human, rejected = [], [], []
    spent = 0
    for finding in findings:
        if max_tokens is not None and spent >= max_tokens:
            verdict = {"verdict": "uncertain", "confidence": 0.0, "tokens": 0,
                       "reason": "not verified: the review's token ceiling was reached"}
        else:
            verdict = check(finding, commit, repo, include_reasoning)
            spent += verdict["tokens"]
        checked = {**finding, "verification": verdict}
        if verdict["verdict"] == "confirmed" and verdict["confidence"] >= threshold:
            confirmed.append(checked)
        elif verdict["verdict"] == "rejected" and finding.get("severity") not in BLOCKING:
            rejected.append(checked)
        else:
            # Uncertain, low-confidence, or a rejected high/critical finding:
            # a wrong drop costs far more than a human look.
            needs_human.append(checked)
    return confirmed, needs_human, rejected
