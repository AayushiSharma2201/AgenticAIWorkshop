"""Chapter 5, Topic 45: what a diff hunk hides, and what the context pack adds. Offline.

Run: python -m demos.ch5.d01_ast_context

Left: the raw diff hunk for the sqli seed (git's usual 3 lines of context),
which is all a diff-only reviewer sees. Right: the context pack that
reviewer/context.py builds with tree-sitter.

Watch for:
- Here the 3 context lines happen to include `term = request.args...` and
  @login_required. That is luck of distance: the list at the end is worked
  out from the changed lines alone (git diff -U0). The pack never depends
  on luck; it always has the whole function with its decorators.
- The route path, what db.get_db() is, and who calls search() are outside
  any hunk. Reachability changes severity.
- Callee signatures and call sites come from the syntax tree at the commit,
  not from the working tree and not from a guess.
"""

import re

from demos.ch1.common import banner, target_and_key
from reviewer.context import build_pack, callees, enclosing_function, find_callers, short_name, signature
from reviewer.tools import git

WIDTH = 62


def side_by_side(left: str, right: str) -> None:
    a, b = left.splitlines(), right.splitlines()
    print(f"  {'RAW DIFF HUNK':<{WIDTH}} | CONTEXT PACK\n  {'-' * WIDTH}-+-{'-' * WIDTH}")
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else ""
        y = b[i] if i < len(b) else ""
        x = x if len(x) <= WIDTH else x[:WIDTH - 1] + "~"
        print(f"  {x:<{WIDTH}} | {y if len(y) <= WIDTH else y[:WIDTH - 1] + '~'}")


def unknowns(hunk: str, source: str, line: int, sha: str, repo) -> list[str]:
    func = enclosing_function(source, line)
    added = [l[1:] for l in hunk.splitlines() if l.startswith("+") and not l.startswith("+++")]
    out = []
    for deco in (l.strip() for l in func["text"].splitlines() if l.strip().startswith("@")):
        if deco not in hunk:
            out.append(f"Decorator {deco}: not in the hunk. It decides who can reach this code.")
    for name in sorted(set(re.findall(r"\{(\w+)\}", " ".join(added)))):
        assigned = [l.strip() for l in func["text"].splitlines() if re.match(rf"\s*{name}\s*=", l)]
        if assigned and assigned[0] not in hunk:
            out.append(f"Where does `{name}` come from? Not in the hunk. The pack shows: {assigned[0]}")
    for called in callees(func["node"]):
        where = signature(sha, repo, short_name(called))
        if where and f"def {short_name(called)}(" not in hunk:
            out.append(f"What is {called}()? Not in the hunk. The pack shows: {where}")
    callers = find_callers(sha, func["name"], repo=repo)
    out.append(f"Who calls {func['name']}()? Not in the hunk. The pack shows: "
               + (", ".join(f"{c['file']}:{c['line']}" for c in callers) or
                  "no Python caller; Flask calls it for its @app.route"))
    return out


def main() -> None:
    repo, key = target_and_key()
    entry = next(e for e in key if e["id"] == "sqli")
    sha, line = entry["sha"], entry["expected"][0]["line"]
    hunk = git(repo, "show", "--no-color", "--format=", "-U3", sha, "--", "app.py").stdout
    hunk = hunk[hunk.index("@@"):]

    banner("sqli: the hunk versus the context pack")
    side_by_side(hunk, build_pack(sha, repo))

    banner("What the changed lines alone (git diff -U0) leave unknown")
    source = git(repo, "show", f"{sha}:app.py").stdout
    bare = git(repo, "show", "--no-color", "--format=", "-U0", sha, "--", "app.py").stdout
    for item in unknowns(bare[bare.index("@@"):], source, line, sha, repo):
        print(f"  - {item}")
    print("\n  A reviewer that sees only the hunk has to guess all of this, or spend tool calls on it.")


if __name__ == "__main__":
    main()
