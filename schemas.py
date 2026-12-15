"""Input and output contracts for a security check of one function.

The input JSON names the function and the file lines it occupies, one line
of source per line number. The output JSON names the vulnerability and the
lines where it was found. Those lines have to be lines of the function;
anything else is a bug in the check.

Input:

    {
      "function": "def search():\\n    term = request.args.get(\\"q\\", \\"\\")\\n    ...",
      "line_numbers": [65, 66, 67, 68, 69, 70, 71]
    }

Output:

    {
      "vulnerability": "CWE-89",
      "line_numbers": [69]
    }
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from reviewer.cwe import CWES

# CWE id -> official name. An output that names anything else is a bug.
VULNERABILITIES = {cwe.id: cwe.name for cwe in CWES.values()}


class ContractError(ValueError):
    """The JSON is not a valid contract. problems lists every break."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class FunctionInput:
    """One function, and the file line number of each of its source lines."""

    function: str
    line_numbers: tuple[int, ...]

    def to_json(self) -> dict:
        return {"function": self.function, "line_numbers": list(self.line_numbers)}

    def json_block(self) -> str:
        return json.dumps(self.to_json(), indent=2)

    @classmethod
    def from_json(cls, data: Any) -> FunctionInput:
        problems = _object_problems(data, "input", {"function", "line_numbers"})
        function = data.get("function") if isinstance(data, dict) else None
        numbers = data.get("line_numbers") if isinstance(data, dict) else None
        if not isinstance(function, str) or not function.strip():
            problems.append("function: expected the function source")
            function = ""
        line_numbers, line_problems = _line_numbers(numbers, "line_numbers")
        problems += line_problems
        if isinstance(function, str) and function.strip() and not line_problems:
            source_lines = function.splitlines()
            if len(source_lines) != len(line_numbers):
                problems.append(
                    f"line_numbers: {len(line_numbers)} line numbers for {len(source_lines)} source lines"
                )
        if problems:
            raise ContractError(problems)
        return cls(function, line_numbers)

    @classmethod
    def from_json_block(cls, text: str) -> FunctionInput:
        return cls.from_json(_loads(text, "input"))


@dataclass(frozen=True)
class VulnerabilityOutput:
    """The vulnerability kind (a CWE id) and the lines it was found on."""

    vulnerability: str
    line_numbers: tuple[int, ...]

    @property
    def name(self) -> str:
        return VULNERABILITIES[self.vulnerability]

    def to_json(self) -> dict:
        return {"vulnerability": self.vulnerability, "line_numbers": list(self.line_numbers)}

    def json_block(self) -> str:
        return json.dumps(self.to_json(), indent=2)

    @classmethod
    def from_json(cls, data: Any) -> VulnerabilityOutput:
        problems = _object_problems(data, "output", {"vulnerability", "line_numbers"})
        kind = data.get("vulnerability") if isinstance(data, dict) else None
        numbers = data.get("line_numbers") if isinstance(data, dict) else None
        if not isinstance(kind, str) or kind not in VULNERABILITIES:
            known = ", ".join(sorted(VULNERABILITIES))
            problems.append(f"vulnerability: expected one of {known}")
            kind = ""
        line_numbers, line_problems = _line_numbers(numbers, "line_numbers")
        problems += line_problems
        if problems:
            raise ContractError(problems)
        return cls(kind, line_numbers)

    @classmethod
    def from_json_block(cls, text: str) -> VulnerabilityOutput:
        return cls.from_json(_loads(text, "output"))


def detect_bugs(function: FunctionInput | dict | str, finding: VulnerabilityOutput | dict | str) -> list[str]:
    """Bugs in either contract, plus findings that cite lines outside the function."""
    bugs: list[str] = []
    parsed_function: FunctionInput | None = None
    parsed_finding: VulnerabilityOutput | None = None
    try:
        parsed_function = function if isinstance(function, FunctionInput) else FunctionInput.from_json(
            _as_data(function, "input"))
    except ContractError as exc:
        bugs.extend(f"input {problem}" if not problem.startswith("input") else problem for problem in exc.problems)
    try:
        parsed_finding = finding if isinstance(finding, VulnerabilityOutput) else VulnerabilityOutput.from_json(
            _as_data(finding, "output"))
    except ContractError as exc:
        bugs.extend(f"output {problem}" if not problem.startswith("output") else problem for problem in exc.problems)
    if parsed_function is None or parsed_finding is None:
        return bugs
    outside = [n for n in parsed_finding.line_numbers if n not in parsed_function.line_numbers]
    if outside:
        bugs.append(
            f"output line_numbers {outside} are not lines of the function {list(parsed_function.line_numbers)}"
        )
    return bugs


# search() in target_app/app.py, used only to show the two JSON shapes.
SEARCH = FunctionInput(
    "def search():\n"
    "    term = request.args.get(\"q\", \"\")\n"
    "    rows = db.get_db().execute(\n"
    "        \"SELECT id, name, dob FROM patients WHERE name LIKE ? ORDER BY name\",\n"
    "        (f\"%{term}%\",),\n"
    "    ).fetchall()\n"
    "    return jsonify([dict(r) for r in rows])",
    (65, 66, 67, 68, 69, 70, 71),
)
SEARCH_FINDING = VulnerabilityOutput("CWE-89", (69,))


def _as_data(value: dict | str, label: str) -> Any:
    if isinstance(value, str):
        return _loads(value, label)
    return value


def _loads(text: str, label: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ContractError([f"{label}: not valid JSON ({exc.msg})"]) from exc


def _object_problems(data: Any, label: str, fields: set[str]) -> list[str]:
    if not isinstance(data, dict):
        return [f"{label}: expected a JSON object"]
    problems = []
    missing = fields - data.keys()
    extra = data.keys() - fields
    if missing:
        problems.append(f"{label}: missing {', '.join(sorted(missing))}")
    if extra:
        problems.append(f"{label}: unknown {', '.join(sorted(extra))}")
    return problems


def _line_numbers(value: Any, field: str) -> tuple[tuple[int, ...], list[str]]:
    if not isinstance(value, list) or not value:
        return (), [f"{field}: expected a non-empty list of line numbers"]
    problems = []
    numbers: list[int] = []
    for index, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            problems.append(f"{field}[{index}]: expected a line number >= 1")
            continue
        numbers.append(item)
    if problems:
        return (), problems
    if numbers != sorted(set(numbers)):
        problems.append(f"{field}: line numbers must be unique and in ascending order")
    return tuple(numbers), problems
