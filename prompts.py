"""System prompt for the security-review applet. Sent on every model call."""

from __future__ import annotations

from pathlib import Path

from schemas import VULNERABILITIES

SKILL_PATH = Path(__file__).resolve().parent / "skills" / "vulnerability-review" / "SKILL.md"


def system_prompt() -> str:
    skill = SKILL_PATH.read_text(encoding="utf-8")
    kinds = ", ".join(sorted(VULNERABILITIES))
    return (
        "You are a security vulnerability reviewer. You review the function you are given "
        "and report only weaknesses you can tie to its line numbers.\n\n"
        f"{skill}\n\n"
        "Reply with only a JSON object, no markdown, in this shape:\n"
        '{"findings": [{"vulnerability": "CWE-89", "line_numbers": [2]}]}\n'
        f"vulnerability must be one of: {kinds}\n"
        "Every line number must be one of the line_numbers in the input. "
        "Use an empty findings list when there is nothing to report. "
        "Do not include a finding you cannot point at."
    )
