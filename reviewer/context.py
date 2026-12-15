"""Chapter 5, Topic 45: AST context with tree-sitter, so the model sees more than the hunk.

A diff hunk shows the changed lines and little else. Whether `term` is user
input, whether the view is behind @login_required, what db.get_db() returns,
who calls the function: all of that sits outside the hunk. build_pack()
gathers it from the syntax tree at the commit, before the model's first
step, so the model starts from the whole function instead of guessing.

tree-sitter parses broken or partial code without raising, which matters
for a reviewer: the code under review is not guaranteed to be valid.
"""

from __future__ import annotations

import re
from pathlib import Path

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from reviewer.harness import Tool
from reviewer.tools import diff_text, git, resolve_commit, safe_path, target_repo

PARSER = Parser(Language(tree_sitter_python.language()))
PACK_LIMIT = 12_000
MODULE_LINES = 30  # module-level changes shown per file (a vendored data file has thousands)


def walk(node: Node):
    yield node
    for child in node.children:
        yield from walk(child)


def _outer(node: Node) -> Node:
    """The decorated_definition around a function, so decorators come with it."""
    return node.parent if node.parent is not None and node.parent.type == "decorated_definition" else node


def functions(source: str) -> list[dict]:
    """Every function in `source`, parsed once: name, start, end (decorators included), node."""
    found = []
    for node in walk(PARSER.parse(source.encode()).root_node):
        if node.type == "function_definition":
            outer = _outer(node)
            found.append({"name": node.child_by_field_name("name").text.decode(),
                          "start": outer.start_point[0] + 1, "end": outer.end_point[0] + 1, "node": node})
    return found


def enclosing_function(source: str, line: int, parsed: list[dict] | None = None) -> dict | None:
    """The innermost function containing `line` (1-based): name, start, end, text, node."""
    inside = [f for f in (parsed if parsed is not None else functions(source)) if f["start"] <= line <= f["end"]]
    if not inside:
        return None
    best = inside[-1]  # pre-order walk: the last match is nested deepest
    return {**best, "text": "\n".join(source.splitlines()[best["start"] - 1:best["end"]])}


def call_name(node: Node) -> str:
    """db.get_db().execute(...) -> "db.get_db().execute": arguments dropped, shape kept."""
    if node.type == "identifier":
        return node.text.decode()
    if node.type == "attribute":
        return f"{call_name(node.child_by_field_name('object'))}.{node.child_by_field_name('attribute').text.decode()}"
    if node.type == "call":
        return call_name(node.child_by_field_name("function")) + "()"
    return node.text.decode()


def callees(function_node: Node) -> list[str]:
    return sorted({call_name(n.child_by_field_name("function"))
                   for n in walk(function_node) if n.type == "call"})


def short_name(called: str) -> str:
    return called.removesuffix("()").rsplit(".", 1)[-1].removesuffix("()")


def _grep(sha: str, repo: Path, pattern: str) -> list[tuple[str, int]]:
    out = git(repo, "grep", "-n", "-I", "-w", "-e", pattern, sha, "--", "*.py").stdout
    hits = []
    for line in out.splitlines():
        _, file, number, _ = line.split(":", 3)
        hits.append((file, int(number)))
    return hits


def find_callers(commit: str, name: str, limit: int = 5, repo: Path | None = None) -> list[dict]:
    """Call sites of `name` at the commit: git grep for candidates, tree-sitter to confirm."""
    repo = Path(repo) if repo else target_repo()
    sha, found, sources = resolve_commit(commit, repo), [], {}
    if not re.fullmatch(r"[A-Za-z_]\w*", name or ""):
        raise ValueError(f"name must be a plain function name, not {name!r}")
    for file, number in _grep(sha, repo, name):
        if file not in sources:
            text = git(repo, "show", f"{sha}:{file}").stdout
            calls = [n for n in walk(PARSER.parse(text.encode()).root_node) if n.type == "call"]
            sources[file] = (text, calls, functions(text))
        source, calls, parsed = sources[file]
        # A real call on that line, not a comment, a string or the definition itself.
        if any(n.start_point[0] == number - 1 and
               short_name(call_name(n.child_by_field_name("function"))) == name for n in calls):
            caller = enclosing_function(source, number, parsed)
            found.append({"file": file, "line": number, "function": caller["name"] if caller else "<module>",
                          "snippet": source.splitlines()[number - 1].strip()})
        if len(found) >= limit:
            break
    return found


def find_callers_tool(commit: str, repo: Path | None = None) -> Tool:
    def run(name: str) -> str:
        hits = find_callers(commit, name, repo=repo)
        return "\n".join(f"{h['file']}:{h['line']} in {h['function']}: {h['snippet']}" for h in hits) \
            or f"No calls to {name} at this commit (a Flask view is called by the framework, via its route)."
    return Tool("find_callers", "Find up to 5 places that call a function, at the reviewed commit "
                "(file:line, calling function, code). Use it to follow untrusted data back to its source.",
                {"type": "object", "properties": {"name": {"type": "string",
                 "description": "Plain function name, e.g. load_preferences"}}, "required": ["name"]}, run)


def changed_lines(sha: str, repo: Path) -> dict[str, dict]:
    """{file: {"added": {new line numbers}, "removed": [(new position, old text)]}}."""
    diff = diff_text(sha, repo, "--unified=0")  # Chapter 9: sha may be a base...head range
    files: dict[str, dict] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = None if line == "+++ /dev/null" else files.setdefault(line[6:], {"added": set(), "removed": []})
        elif line.startswith("@@") and current is not None:
            start, count = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line).groups()
            position = int(start)
            current["added"].update(range(position, position + int(count or 1)))
        elif line.startswith("-") and not line.startswith("---") and current is not None:
            current["removed"].append((max(position, 1), line[1:]))
    return files


def signature(sha: str, repo: Path, name: str) -> str | None:
    for file, number in _grep(sha, repo, f"def {name}"):
        source = git(repo, "show", f"{sha}:{file}").stdout
        line = source.splitlines()[number - 1].strip()
        if line.startswith(("def ", "async def ")):
            return f"{file}:{number}  {line}"
    return None


def function_section(sha: str, repo: Path, file: str, func: dict, added: set, removed: list) -> str:
    lines = func["text"].splitlines()
    body = "\n".join(f"{n:>4} {'>>' if n in added else '  '} {text}"
                     for n, text in enumerate(lines, func["start"]))
    gone = [f"  - {text.strip()}  (was near line {pos})" for pos, text in removed
            if func["start"] <= pos <= func["end"]]
    local, library = [], []
    for called in callees(func["node"]):
        where = signature(sha, repo, short_name(called))
        local.append(f"  {called}: {where}") if where else library.append(called)
    calls = local + ([f"  library/builtin: {', '.join(library)}"] if library else [])
    callers = find_callers(sha, func["name"], repo=repo)
    sites = [f"  {h['file']}:{h['line']} in {h['function']}: {h['snippet']}" for h in callers] or \
        ["  none in the repo (a Flask view is called by the framework, through its route)"]
    return "\n".join([f"## {file} :: {func['name']} (lines {func['start']}-{func['end']}; >> = changed)",
                      body, *(["Removed by this commit:", *gone] if gone else []),
                      "Calls:", *calls, "Called from:", *sites])


def build_pack(commit: str, repo: Path | None = None, limit: int = PACK_LIMIT) -> str:
    """For each changed function: its full text, callee signatures and call sites. Capped."""
    repo = Path(repo) if repo else target_repo()
    sha = resolve_commit(commit, repo)
    sections = []
    # Smallest changes first, so a 6,000-line data file cannot push them past the cap.
    for file, change in sorted(changed_lines(commit, repo).items(), key=lambda kv: len(kv[1]["added"])):
        source = git(repo, "show", f"{sha}:{safe_path(file, repo)}").stdout
        loose, seen = [], set()
        parsed = functions(source) if file.endswith(".py") else []
        positions = sorted(change["added"] | {pos for pos, _ in change["removed"]})
        for number in positions:
            func = enclosing_function(source, number, parsed)
            if func is None:
                loose.append(number)
            elif func["start"] not in seen:
                seen.add(func["start"])
                sections.append(function_section(sha, repo, file, func, change["added"], change["removed"]))
        text = source.splitlines()
        shown = [n for n in loose if n in change["added"] and n <= len(text) and text[n - 1].strip()]
        if shown:
            more = f"\n  ... and {len(shown) - MODULE_LINES} more changed lines" if len(shown) > MODULE_LINES else ""
            sections.append(f"## {file} :: module level (changed lines)\n" + "\n".join(
                f"{n:>4} >> {text[n - 1]}" for n in shown[:MODULE_LINES]) + more)
    pack = f"# Context pack for {sha[:7]}\n\n" + "\n\n".join(sections)
    if len(pack) > limit:
        cut = len(pack) - limit
        pack = pack[:limit] + (f"\n[truncated: {cut} of {len(pack)} characters cut. "
                               "Use read_file and find_callers for the rest.]")
    return pack
