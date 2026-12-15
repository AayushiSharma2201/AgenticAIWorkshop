"""What each tool is, when to call it, and the input and output contracts.

`invoke` checks the input, runs the tool, and checks the output. The model
does not see this module's wording until a caller asks for `descriptions`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from toolset import CommandResult, EditResult, TextMatch, ToolError, Toolset


class InvokeError(ValueError):
    """The call broke an input or output contract, or named an unknown tool."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class ToolDescription:
    name: str
    about: str
    when: str
    input_contract: dict
    output_contract: dict


@dataclass(frozen=True)
class _Tool:
    description: ToolDescription
    run: Callable[[Toolset, dict], Any]


def _object(required: list[str], properties: dict) -> dict:
    return {"type": "object", "required": required, "properties": properties}


def _string(description: str) -> dict:
    return {"type": "string", "description": description}


def _integer(description: str) -> dict:
    return {"type": "integer", "description": description}


_TOOLS: dict[str, _Tool] = {}


def _register(description: ToolDescription, run: Callable[[Toolset, dict], Any]) -> None:
    _TOOLS[description.name] = _Tool(description, run)


_register(
    ToolDescription(
        "read_file",
        "Read a text file inside the tool root, optionally a line range.",
        "Call when you need the source of a file before reviewing or editing it.",
        _object(
            ["path"],
            {
                "path": _string("Path relative to the tool root."),
                "start_line": _integer("First line to return. Defaults to 1."),
                "end_line": _integer("Last line to return. Defaults to the end of the file."),
            },
        ),
        _object(["text"], {"text": _string("The file text, without added line numbers.")}),
    ),
    lambda tools, args: {"text": tools.read_file(args["path"], args.get("start_line", 1), args.get("end_line"))},
)

_register(
    ToolDescription(
        "write_file",
        "Create or replace a text file inside the tool root.",
        "Call when the whole file should be written in one shot.",
        _object(
            ["path", "content"],
            {"path": _string("Path relative to the tool root."), "content": _string("Full new text.")},
        ),
        _object(["path"], {"path": _string("Path that was written, relative to the root.")}),
    ),
    lambda tools, args: {"path": tools.write_file(args["path"], args["content"])},
)

_register(
    ToolDescription(
        "edit_file",
        "Replace one exact occurrence of text in a file.",
        "Call when a single unique snippet should change and the rest of the file must stay.",
        _object(
            ["path", "old", "new"],
            {
                "path": _string("Path relative to the tool root."),
                "old": _string("Exact text to replace. Must occur once."),
                "new": _string("Text to put in its place."),
            },
        ),
        _object(
            ["path", "line_numbers"],
            {
                "path": _string("File that was edited."),
                "line_numbers": {"type": "array", "items": {"type": "integer"}, "description": "Lines the new text occupies."},
            },
        ),
    ),
    lambda tools, args: _edit(tools.edit_file(args["path"], args["old"], args["new"])),
)

_register(
    ToolDescription(
        "search",
        "Find an exact piece of text and report the file and line of each hit.",
        "Call when you know a string and need the lines that contain it.",
        _object(
            ["text"],
            {
                "text": _string("Exact text to find."),
                "path": _string("File or directory relative to the root. Defaults to the whole root."),
            },
        ),
        {
            "type": "object",
            "required": ["matches"],
            "properties": {
                "matches": {
                    "type": "array",
                    "items": _object(
                        ["path", "line_number", "line"],
                        {
                            "path": _string("File the hit is in."),
                            "line_number": _integer("Line of the hit."),
                            "line": _string("The line of text."),
                        },
                    ),
                }
            },
        },
    ),
    lambda tools, args: {"matches": [_match(hit) for hit in tools.search(args["text"], args.get("path", "."))]},
)

_register(
    ToolDescription(
        "run_command",
        "Run a program with an argument list. There is no shell.",
        "Call when a local tool must run, and only with a program name plus arguments.",
        _object(
            ["args"],
            {
                "args": {"type": "array", "items": {"type": "string"}, "description": "Program and arguments."},
                "timeout": {"type": "number", "description": "Seconds before the command is stopped."},
            },
        ),
        _object(
            ["args", "returncode", "stdout", "stderr"],
            {
                "args": {"type": "array", "items": {"type": "string"}},
                "returncode": _integer("Process exit code."),
                "stdout": _string("Standard output, possibly truncated."),
                "stderr": _string("Standard error, possibly truncated."),
            },
        ),
    ),
    lambda tools, args: _command(tools.run_command(args["args"], args.get("timeout", 20))),
)


class Invoker:
    """Run a named tool against one directory, checking both contracts."""

    def __init__(self, root: Path | str) -> None:
        self.tools = Toolset(root)

    def descriptions(self) -> list[ToolDescription]:
        return [tool.description for tool in _TOOLS.values()]

    def invoke(self, name: str, arguments: dict) -> dict:
        tool = _TOOLS.get(name)
        if tool is None:
            raise InvokeError([f"unknown tool {name!r}"])
        if not isinstance(arguments, dict):
            raise InvokeError(["arguments must be an object"])
        problems = _check_input(tool.description.input_contract, arguments)
        if problems:
            raise InvokeError(problems)
        try:
            result = tool.run(self.tools, arguments)
        except ToolError as exc:
            raise InvokeError([str(exc)]) from exc
        problems = _check_output(tool.description.output_contract, result)
        if problems:
            raise InvokeError(problems)
        return result


def _edit(result: EditResult) -> dict:
    return {"path": result.path, "line_numbers": list(result.line_numbers)}


def _match(hit: TextMatch) -> dict:
    return {"path": hit.path, "line_number": hit.line_number, "line": hit.line}


def _command(result: CommandResult) -> dict:
    return {
        "args": list(result.args),
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _check_input(contract: dict, arguments: dict) -> list[str]:
    allowed = set(contract["properties"])
    problems = [f"input: missing {name}" for name in contract["required"] if name not in arguments]
    problems += [f"input: unknown {name}" for name in arguments if name not in allowed]
    for name, value in arguments.items():
        if name not in allowed:
            continue
        if value is None and name not in contract["required"]:
            continue
        problems += _type_problem(f"input.{name}", contract["properties"][name], value)
    return problems


def _check_output(contract: dict, result: Any) -> list[str]:
    if not isinstance(result, dict):
        return ["output: expected an object"]
    problems = [f"output: missing {name}" for name in contract.get("required", []) if name not in result]
    for name, schema in contract.get("properties", {}).items():
        if name in result:
            problems += _type_problem(f"output.{name}", schema, result[name])
    return problems


def _type_problem(label: str, schema: dict, value: Any) -> list[str]:
    kind = schema.get("type")
    if kind == "string" and isinstance(value, str):
        return []
    if kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
        return []
    if kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
        return []
    if kind == "array" and isinstance(value, list):
        item = schema.get("items", {})
        problems = []
        for index, entry in enumerate(value):
            problems += _type_problem(f"{label}[{index}]", item, entry)
        return problems
    if kind == "object" and isinstance(value, dict):
        return _check_output(schema, value)
    if kind == "integer" and value is None and label.endswith("end_line"):
        return []
    return [f"{label}: expected {kind}"]
