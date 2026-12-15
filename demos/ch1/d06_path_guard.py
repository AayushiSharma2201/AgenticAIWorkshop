"""Chapter 1, Topic 7: the tools refuse paths and commits they should not touch.

Offline: no API key needed. Uses TARGET_REPO if it has been built, otherwise
builds a throwaway copy in a temp dir (work/ is never touched).
Run: python -m demos.ch1.d06_path_guard

Watch for: the refusals come back as ordinary ERROR strings, exactly as the
model would see them, so the loop carries on. "reports/../../config.py"
looks like it stays inside the repo, but resolves outside it. A commit like
"--output=/tmp/x" is rejected before git ever runs, because git would read
it as an option that writes a file.
"""

import tempfile
from pathlib import Path

from demos.ch1.common import banner, has_repo, table
from reviewer.harness import Registry
from reviewer.tools import git, make_tools, target_repo
from scripts import make_target_repo

PATHS = ["app.py", "../../.env", "/etc/passwd", "reports/../../config.py"]


def main() -> None:
    repo = target_repo()
    if not has_repo(repo):
        repo = Path(tempfile.mkdtemp()) / "target"
        print(f"(TARGET_REPO not built; building a throwaway copy in {repo})")
        make_target_repo.build(repo, repo.parent / "seeds.json")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()

    registry = Registry()
    for tool in make_tools(head, repo):
        registry.register(tool)

    banner(f"Topic 7: read_file at commit {head[:7]}")
    rows = []
    for path in PATHS:
        out = registry.run("read_file", {"path": path})
        verdict = "REFUSED" if out.startswith("ERROR") else "allowed"
        rows.append([repr(path), verdict, out.splitlines()[0][:90]])
    table(["path", "verdict", "what the model sees (first line)"], rows)

    banner('Topic 7: a "commit" that is really a git option')
    try:
        make_tools("--output=/tmp/x", repo)
        print("  allowed (this should never happen)")
    except ValueError as exc:
        print(f"  REFUSED before running git: {exc}")


if __name__ == "__main__":
    main()
