"""Show a contract check failing, then recovering on a live model call.

Run from the repo root:

    python scripts/contract_recover_live.py

Part 1 never calls the network. Two bad findings are checked against the
function contract and the run stops. Part 2 repeats the first bad finding,
then asks OpenRouter for a corrected JSON object and checks that too.

The key is read from .env and is never printed.
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import llm
from schemas import VULNERABILITIES, FunctionInput, VulnerabilityOutput, detect_bugs

FUNCTION = FunctionInput(
    "def lookup(user_id):\n"
    "    query = f\"SELECT * FROM users WHERE id = {user_id}\"\n"
    "    return db.execute(query)",
    (1, 2, 3),
)
BAD_KIND = '{"vulnerability": "sqli", "line_numbers": [2]}'
BAD_LINE = '{"vulnerability": "CWE-89", "line_numbers": [99]}'
KEY_RE = re.compile(r"sk-or-v1-[0-9a-fA-F]+")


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


def show(attempt: int, total: int, raw: str, bugs: list[str], delay: float | None) -> None:
    print(f"  attempt {attempt}/{total}  FAILED  contract", flush=True)
    print(f"    output: {raw}", flush=True)
    for bug in bugs:
        print(f"    {bug}", flush=True)
    if delay is None:
        print("    no attempts left", flush=True)
        return
    print(f"    waiting {delay:.2f}s, then retrying", flush=True)
    time.sleep(delay)


def json_object(text: str) -> str:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return text.strip()
    return text[start:end + 1]


def prompt_for(bugs: list[str] | None) -> str:
    kinds = ", ".join(sorted(VULNERABILITIES))
    lines = ", ".join(str(n) for n in FUNCTION.line_numbers)
    text = (
        "Check this function. Reply with only a JSON object, no markdown:\n"
        '{"vulnerability": "<CWE id>", "line_numbers": [<line numbers>]}\n'
        f"vulnerability must be one of: {kinds}\n"
        f"every line number must be one of: {lines}\n\n"
        f"{FUNCTION.json_block()}\n"
    )
    if bugs:
        text += "\nThe previous output failed the contract:\n" + "\n".join(f"- {bug}" for bug in bugs)
        text += "\nReply with only the corrected JSON object."
    return text


def give_up() -> None:
    print("\n1. Gives up — unknown vulnerability, then a line outside the function", flush=True)
    bad = [BAD_KIND, BAD_LINE]
    last: list[str] = []
    for index, raw in enumerate(bad, 1):
        last = detect_bugs(FUNCTION, raw)
        delay = 0.5 if index < len(bad) else None
        show(index, len(bad), raw, last, delay)
    print(f"  ENDED IN ERROR: {'; '.join(last)}", flush=True)


def recover() -> None:
    print("\n2. Recovers — the same bad output, then a live call checked against the contract", flush=True)
    total = 3
    bugs = detect_bugs(FUNCTION, BAD_KIND)
    show(1, total, BAD_KIND, bugs, 0.5)

    feedback: list[str] | None = None
    for attempt in (2, 3):
        try:
            reply = llm.chat(prompt_for(feedback), max_tokens=200, timeout=45).text.strip()
        except llm.LLMError as exc:
            print(f"  ENDED IN ERROR: {KEY_RE.sub('[key]', str(exc))}", flush=True)
            return
        raw = json_object(reply)
        bugs = detect_bugs(FUNCTION, raw)
        if not bugs:
            finding = VulnerabilityOutput.from_json_block(raw)
            print(f"  attempt {attempt}/{total}  passed the contract", flush=True)
            print("  RECOVERED", flush=True)
            print(f"    {finding.json_block().replace(chr(10), chr(10) + '    ')}", flush=True)
            print(f"    {finding.vulnerability}: {finding.name}", flush=True)
            return
        delay = 0.5 if attempt < total else None
        show(attempt, total, raw, bugs, delay)
        feedback = bugs
    print(f"  ENDED IN ERROR: {'; '.join(bugs)}", flush=True)


def main() -> None:
    load_env()
    print("Contract recovery demo. The key stays in .env and is not printed.", flush=True)
    print("Input:", flush=True)
    print(FUNCTION.json_block(), flush=True)
    give_up()
    recover()


if __name__ == "__main__":
    main()
