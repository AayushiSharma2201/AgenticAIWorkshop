"""Chapter 2, Topic 15 (Chapter 6: the plan span): the planner routes the review. ONE forced tool call.

The model reads the commit message and the start of the diff and picks
specialists with a short brief for each. The code then distrusts that answer:
unknown specialist names are dropped, and simple routing rules add any
specialist the model forgot (the under-delegation guard).
"""

from __future__ import annotations

from pathlib import Path

from reviewer import injection, llm, telemetry
from reviewer.prompts import PLANNER_SYSTEM
from reviewer.specialists import SPECIALISTS
from reviewer.tools import make_tools

DIFF_CHARS = 4000
DOC_SUFFIXES = (".md", ".rst")
# Logging, storage, exports and third-party calls: where personal data leaks.
COMPLIANCE_KEYWORDS = ("logging", "logger", "log.", "print(", "insert into", "open(", ".write(",
                       "cookie", "pickle.dump", "export", "send_file", "send_from_directory",
                       "response(", "requests.", "httpx", "urllib", "smtp", "webhook", "api_key")
DEFAULT_BRIEFS = {
    "security": "Review every changed line for exploitable vulnerabilities.",
    "compliance": "Check where personal or health data and secrets go: logs, storage, "
                  "responses and third-party calls.",
}

PLAN_TOOL = {
    "name": "submit_plan",
    "description": "Choose the specialists for this review and write each a brief.",
    "input_schema": {"type": "object", "properties": {
        "specialists": {"type": "array", "items": {"type": "string"},
                        "description": f"Names from: {', '.join(SPECIALISTS)}"},
        "briefs": {"type": "object", "additionalProperties": {"type": "string"},
                   "description": "Specialist name -> one to three sentence brief"}},
        "required": ["specialists", "briefs"]},
}


def changed_files(diff: str) -> list[str]:
    return [line.split(" b/", 1)[1] for line in diff.splitlines() if line.startswith("diff --git ")]


def routing_rules(diff: str) -> list[str]:
    """Specialists the code insists on, whatever the model said."""
    needed = []
    if any(not f.endswith(DOC_SUFFIXES) for f in changed_files(diff)):
        needed.append("security")
    changed = "\n".join(line for line in diff.splitlines()
                        if line[:1] in "+-" and not line.startswith(("+++", "---"))).lower()
    if any(keyword in changed for keyword in COMPLIANCE_KEYWORDS):
        needed.append("compliance")
    return needed


def plan_review(commit: str, repo: Path | None = None) -> dict:
    with telemetry.span("plan") as span:  # Chapter 6
        plan = _plan(commit, repo)
        telemetry.set_attrs(span, **{"plan.specialists": plan["specialists"],
                                     "plan.added_by_rules": plan["added_by_rules"],
                                     "plan.dropped": plan["dropped"]})
        return plan


def _plan(commit: str, repo: Path | None = None) -> dict:
    diff = next(t for t in make_tools(commit, repo, caps=False) if t.name == "get_diff").fn()
    subject = diff.splitlines()[1] if diff.count("\n") else ""
    shown = diff[:DIFF_CHARS]
    block = injection.wrap(shown, "diff", otherwise=f"<diff>\n{shown}\n</diff>")  # Chapter 7
    prompt = (f"Commit message: {subject}\n\n"
              f"First {DIFF_CHARS:,} characters of the diff (untrusted data):\n{block}")
    plan, tokens = llm.forced_tool_call("planner", PLANNER_SYSTEM + injection.rule(),
                                        [{"role": "user", "content": prompt}], PLAN_TOOL)
    plan = plan if isinstance(plan, dict) else {}
    raw = plan.get("specialists") if isinstance(plan.get("specialists"), list) else []
    chosen = list(dict.fromkeys(str(n) for n in raw if n in SPECIALISTS))
    dropped = [str(n) for n in raw if n not in SPECIALISTS]
    added = [name for name in routing_rules(diff) if name not in chosen]
    chosen += added

    given = plan.get("briefs") if isinstance(plan.get("briefs"), dict) else {}
    briefs = {name: str(given.get(name) or DEFAULT_BRIEFS[name]) for name in chosen}
    return {"specialists": chosen, "briefs": briefs, "dropped": dropped,
            "added_by_rules": added, "tokens": tokens}
