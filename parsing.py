"""Turn a model reply into findings, and reject anything the contracts refuse."""

from __future__ import annotations

import json
from typing import Any

from schemas import ContractError, FunctionInput, VulnerabilityOutput, detect_bugs


def parse_llm_response(text: str, function: FunctionInput | None = None) -> list[VulnerabilityOutput]:
    """Parse a findings object. Raises ContractError when the shape or the lines are wrong."""
    data = _json_object(text)
    items = _finding_items(data)
    findings: list[VulnerabilityOutput] = []
    problems: list[str] = []
    for index, item in enumerate(items):
        try:
            finding = VulnerabilityOutput.from_json(item)
        except ContractError as exc:
            problems.extend(f"findings[{index}] {problem}" for problem in exc.problems)
            continue
        if function is not None:
            bugs = detect_bugs(function, finding)
            problems.extend(f"findings[{index}] {bug}" for bug in bugs if bug.startswith("output "))
            if any(not bug.startswith("output ") for bug in bugs):
                problems.extend(f"findings[{index}] {bug}" for bug in bugs if not bug.startswith("output "))
        if not problems:
            findings.append(finding)
    if problems:
        raise ContractError(problems)
    return findings


def _json_object(text: str) -> Any:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise ContractError(["output: no JSON object in the model reply"])
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ContractError([f"output: not valid JSON ({exc.msg})"]) from exc


def _finding_items(data: Any) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "findings" in data:
        findings = data["findings"]
        if not isinstance(findings, list):
            raise ContractError(["output: findings must be a list"])
        extra = set(data) - {"findings"}
        if extra:
            raise ContractError([f"output: unknown {', '.join(sorted(extra))}"])
        return findings
    if isinstance(data, dict) and "vulnerability" in data:
        return [data]
    raise ContractError(["output: expected {\"findings\": [...]} "])
