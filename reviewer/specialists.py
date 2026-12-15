"""Chapter 2, Topic 16 (Chapter 4, Topic 44; Chapter 6, Topic 55; Chapter 8, Topic 70): specialists, each with its own prompt, tools and budget.

A specialist is the Chapter 1 agent with a narrower job. Each run gets a
fresh registry built from its allow-list and a fresh message list, so one
specialist never sees another's context (or another's mistakes).

Chapter 4: with --mcp, each allow-list grows by MCP_TOOLS. Without it,
nothing here changes.

Chapter 5: "security" is now the static code checker (reviewer/checker.py):
its own prompt, report schema and validator, a context pack and scanner
signals in its first message, and severities set by the rubric.

Chapter 8: "compliance" searches the knowledge base (search_controls) and
must cite controls it was shown; COMPLIANCE_GET_POLICY=1 (or
RunOptions.get_policy) brings back Chapter 2's get_policy and its rule.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from reviewer.harness import CONTEXT_LIMIT, Budget, Hooks, Registry, Step, Tool, run_agent
from reviewer import checker, telemetry
from reviewer.context import find_callers_tool
from reviewer.kb import cite, retrieve
from reviewer.prompts import COMPLIANCE_KB_SYSTEM, COMPLIANCE_SYSTEM, MCP_HINTS, make_task
from reviewer.schema import SUBMIT_SPEC, make_validator
from reviewer.tools import make_policy_tool, make_reader, make_tools, policy_sections

SPECIALISTS = {
    "security": {"system": checker.CHECKER_SYSTEM, "checker": True,
                 "tools": ["get_diff", "read_file", "search_code", "find_callers"],
                 "max_steps": 14, "max_tokens": 180_000},
    "compliance": {"system": COMPLIANCE_KB_SYSTEM, "tools": ["get_diff", "read_file", "search_controls"],
                   "max_steps": 10, "max_tokens": 120_000},
}

# Chapter 4, Topic 44: extra tools from MCP servers. Read-only tools only:
# no specialist ever gets repo__comment_on_commit or tickets__create_issue.
MCP_TOOLS = {
    # Chapter 5: the checker gets scanner results as signals, not as tools.
    "security": ["app__get_route_policy", "cve__lookup_package"],
    "compliance": ["app__get_field_classification", "tickets__search_issues"],
}


@dataclass
class RunOptions:
    """Switches the --break demos flip. Defaults are the safe, fixed behaviour."""
    repo: Path | None = None
    caps: bool | None = None          # None: tools.CAPS_ENABLED (on)
    trim: bool = True                 # Chapter 1 context trimming
    bare_policy_miss: bool = False    # get_policy misses say only "not found"
    loop_guard: bool = True           # repeat and cycle detection
    context_limit: int | None = CONTEXT_LIMIT
    mcp_tools: dict[str, Tool] | None = None  # Chapter 4 --mcp: bridged tools by name
    signals: bool = True              # Chapter 5: give the checker scanner signals
    defences: str = "all"             # Chapter 7: none | delimit | detect | all
    get_policy: bool = field(         # Chapter 8: compliance uses get_policy, not search_controls
        default_factory=lambda: os.environ.get("COMPLIANCE_GET_POLICY") == "1")


def require_policy_citation(validate: Callable) -> Callable:
    """Compliance findings must name the policy section they rely on."""
    ids = list(policy_sections())

    def checked(data):
        ok, message = validate(data)
        problems = [] if ok else [message]
        found = data.get("findings") if isinstance(data, dict) else None
        for i, finding in enumerate(found if isinstance(found, list) else []):
            text = finding.get("recommendation", "") if isinstance(finding, dict) else ""
            if not any(section in str(text) for section in ids):
                problems.append(f"findings[{i}].recommendation must cite a policy section ID "
                                f"({', '.join(ids)})")
        return (False, "; ".join(problems)) if problems else (True, "ok")

    return checked


def run_specialist(name: str, commit: str, brief: str, on_step: Callable[[Step], None] | None = None,
                   trace: bool = False, options: RunOptions | None = None,
                   max_tokens: int | None = None, attempt: int = 1) -> dict:
    """Chapter 6: one span per run; attempt > 1 means Temporal is retrying it."""
    with telemetry.span(f"specialist {name}", {"specialist.name": name, "specialist.attempt": attempt}) as span:
        result = _run_specialist(name, commit, brief, on_step, trace, options, max_tokens)
        report = result["report"] or {}
        telemetry.set_attrs(span, **{"specialist.stop_reason": result["stop_reason"],
                                     "specialist.findings": len(report.get("findings") or []),
                                     "specialist.steps": result["steps"],
                                     "specialist.tokens": result["tokens"]})
        return result


def _run_specialist(name: str, commit: str, brief: str, on_step, trace: bool,
                    options: RunOptions | None, max_tokens: int | None) -> dict:
    spec, options = SPECIALISTS[name], options or RunOptions()
    pool = {tool.name: tool for tool in make_tools(commit, options.repo, caps=options.caps)}
    pool["get_policy"] = make_policy_tool(options.bare_policy_miss)
    pool["find_callers"] = find_callers_tool(commit, options.repo)
    retrieved: set = set()  # Chapter 8: every control search_controls showed this run
    pool["search_controls"] = retrieve.make_search_tool(retrieved)
    names, system = list(spec["tools"]), spec["system"]
    if name == "compliance" and options.get_policy:
        names, system = [n if n != "search_controls" else "get_policy" for n in names], COMPLIANCE_SYSTEM
    if options.mcp_tools:
        pool.update(options.mcp_tools)
        names += MCP_TOOLS[name]
        system += MCP_HINTS[name]

    registry = Registry()  # fresh per run: only this specialist's tools
    for tool_name in names:
        registry.register(pool[tool_name])
    allowed = set(names)
    hooks = Hooks(allowed) if options.loop_guard else \
        Hooks(allowed, max_repeats=10**9, detect_cycles=False)

    read, submit, extra = make_reader(commit, options.repo), SUBMIT_SPEC, {}
    if spec.get("checker"):
        prepared = checker.prepare(commit, options.repo, options.signals)
        validate = checker.make_checker_validator(read, prepared["signals"])
        task, submit = checker.task(commit, prepared, options.signals), checker.SUBMIT_SPEC
        extra = {"signals": prepared["signals"]}  # for the cross-check after verify
    else:
        validate, task = make_validator(read), make_task(commit)
    if name == "compliance":
        validate = require_policy_citation(validate) if options.get_policy else \
            cite.require_controls(validate, retrieved)
    budget = Budget(max_steps=spec["max_steps"],
                    max_tokens=min(spec["max_tokens"], max_tokens or spec["max_tokens"]))
    task += f"\n\nBrief from the planner: {brief}" if brief else ""

    run = run_agent(system, task, registry, submit, validate, budget, hooks,
                    on_step=on_step, trace=trace, trim_keep=4 if options.trim else None,
                    context_limit=options.context_limit)
    report = checker.apply_rubric(run.report) if spec.get("checker") and run.report else run.report
    return {"specialist": name, "stop_reason": run.stop_reason, "report": report,
            "tokens": run.tokens, "steps": len(run.steps), "detail": run.detail, **extra}
