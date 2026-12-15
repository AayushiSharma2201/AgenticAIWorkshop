"""Local checks for the weaknesses the skill names. No model call."""

from __future__ import annotations

import ast
import re

from schemas import VulnerabilityOutput

_SECRET_NAME = re.compile(r"(api_key|apikey|password|secret|token)", re.I)
_SQL = re.compile(r"\b(select|insert|update|delete|where)\b", re.I)


def scan(source: str) -> list[VulnerabilityOutput]:
    """Findings a pattern can defend without guessing. Line numbers are file lines."""
    tree = ast.parse(source)
    found: list[VulnerabilityOutput] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            _secret(node, found)
            if _dynamic_sql(node.value):
                found.append(VulnerabilityOutput("CWE-89", (node.lineno,)))
        elif isinstance(node, ast.Call):
            _call(node, found)
        elif isinstance(node, ast.If):
            _check_then_act(node, found)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _missing_auth(node, found)
    return _unique(found)


def _secret(node: ast.Assign, found: list[VulnerabilityOutput]) -> None:
    if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
        return
    if len(node.value.value) < 8:
        return
    for target in node.targets:
        if isinstance(target, ast.Name) and _SECRET_NAME.search(target.id):
            found.append(VulnerabilityOutput("CWE-798", (node.lineno,)))


def _call(node: ast.Call, found: list[VulnerabilityOutput]) -> None:
    name = _call_name(node.func)
    if name in {"execute", "executemany"} and node.args and _dynamic_sql(node.args[0]):
        found.append(VulnerabilityOutput("CWE-89", (node.lineno,)))
    if name == "loads" and _receiver(node.func) == "pickle":
        found.append(VulnerabilityOutput("CWE-502", (node.lineno,)))
    if name == "load" and _receiver(node.func) == "yaml" and not _safe_loader(node):
        found.append(VulnerabilityOutput("CWE-502", (node.lineno,)))
    if name == "join" and _receiver(node.func) in {"path", "os"} and any(isinstance(arg, ast.Name) for arg in node.args):
        found.append(VulnerabilityOutput("CWE-22", (node.lineno,)))
    if name in {"info", "debug", "warning", "error"} and _mentions_secret(node):
        found.append(VulnerabilityOutput("CWE-532", (node.lineno,)))
    if _keyword_true(node, "shell"):
        found.append(VulnerabilityOutput("CWE-78", (node.lineno,)))
    if isinstance(node.func, ast.Name) and node.func.id == "eval":
        found.append(VulnerabilityOutput("CWE-78", (node.lineno,)))


def _check_then_act(node: ast.If, found: list[VulnerabilityOutput]) -> None:
    if _calls_named(node.test, "exists") and _calls_named(node, "open"):
        found.append(VulnerabilityOutput("CWE-367", (node.lineno,)))
    if _is_not_in(node.test) and _calls_named(node, "add"):
        found.append(VulnerabilityOutput("CWE-362", (node.lineno,)))


def _missing_auth(node: ast.FunctionDef | ast.AsyncFunctionDef, found: list[VulnerabilityOutput]) -> None:
    names = [_decorator_name(item) for item in node.decorator_list]
    if any(name in {"route", "get", "post", "put", "delete", "patch"} for name in names):
        if not any(re.search(r"login|auth|permission", name, re.I) for name in names):
            found.append(VulnerabilityOutput("CWE-306", (node.lineno,)))
    for child in ast.walk(node):
        if isinstance(child, ast.Assign) and isinstance(child.value, ast.JoinedStr):
            target = child.targets[0] if child.targets else None
            if isinstance(target, ast.Name) and target.id in {"prompt", "messages"}:
                if any(isinstance(part, ast.FormattedValue) for part in child.value.values):
                    found.append(VulnerabilityOutput("CWE-1427", (child.lineno,)))


def _dynamic_sql(node: ast.expr) -> bool:
    if isinstance(node, ast.JoinedStr):
        return _sql_text(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return _sql_text(node.left)
    if isinstance(node, ast.Call) and _call_name(node.func) == "format":
        return _sql_text(node.func.value if isinstance(node.func, ast.Attribute) else node)
    return False


def _sql_text(node: ast.AST) -> bool:
    chunks: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            chunks.append(child.value)
    return bool(_SQL.search(" ".join(chunks)))


def _safe_loader(node: ast.Call) -> bool:
    for keyword in node.keywords:
        if keyword.arg == "Loader":
            return _call_name(keyword.value) in {"SafeLoader", "CSafeLoader"} or (
                isinstance(keyword.value, ast.Attribute) and keyword.value.attr in {"SafeLoader", "CSafeLoader"}
            )
    return False


def _mentions_secret(node: ast.Call) -> bool:
    for arg in node.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and _SECRET_NAME.search(arg.value):
            return True
        if isinstance(arg, ast.Name) and _SECRET_NAME.search(arg.id):
            return True
    return False


def _keyword_true(node: ast.Call, name: str) -> bool:
    return any(keyword.arg == name and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
               for keyword in node.keywords)


def _is_not_in(node: ast.AST) -> bool:
    return isinstance(node, ast.Compare) and any(isinstance(op, ast.NotIn) for op in node.ops)


def _calls_named(node: ast.AST, name: str) -> bool:
    return any(isinstance(child, ast.Call) and _call_name(child.func) == name for child in ast.walk(node))


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _receiver(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        value = node.value
        if isinstance(value, ast.Name):
            return value.id
        if isinstance(value, ast.Attribute):
            return value.attr
    return ""


def _decorator_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    return _call_name(target)


def _unique(found: list[VulnerabilityOutput]) -> list[VulnerabilityOutput]:
    seen: set[tuple[str, tuple[int, ...]]] = set()
    out: list[VulnerabilityOutput] = []
    for finding in found:
        key = (finding.vulnerability, finding.line_numbers)
        if key not in seen:
            seen.add(key)
            out.append(finding)
    return out
