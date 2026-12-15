"""Commit the worktree and push it. Refuses to include .env or prompt logs.

    python autopush.py "why this change exists"
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BLOCKED = {".env", "work/prompts.jsonl"}


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False)


def main() -> None:
    message = " ".join(sys.argv[1:]).strip() or "Update the workshop review applet."
    status = run("git", "status", "--porcelain")
    if status.returncode != 0:
        sys.exit(status.stderr.strip() or "git status failed")
    paths = []
    for line in status.stdout.splitlines():
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path in BLOCKED or path.startswith("work/"):
            continue
        paths.append(path)
    if not paths:
        print("Nothing to commit.")
        return
    added = run("git", "add", "--", *paths)
    if added.returncode != 0:
        sys.exit(added.stderr.strip() or "git add failed")
    committed = run("git", "commit", "-m", message)
    if committed.returncode != 0:
        sys.exit(committed.stderr.strip() or committed.stdout.strip() or "git commit failed")
    print(committed.stdout.strip())
    pushed = run("git", "push")
    if pushed.returncode != 0:
        sys.exit(pushed.stderr.strip() or "git push failed")
    print(pushed.stdout.strip() or pushed.stderr.strip())


if __name__ == "__main__":
    main()
