"""Chapter 0 (course setup): building blocks for seeds in scripts/seeds.py.

A seed is one commit in the target repo that plants (or, for a negative
control, deliberately does not plant) a reviewable issue. Seeds edit files
with the small helpers below. Each helper fails loudly if its anchor text is
missing or ambiguous, so a change to the base app can never make a seed
silently plant nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# The marker every new route is inserted above, so routes stay above main.
MAIN_GUARD = '\n\nif __name__ == "__main__":'


class SeedError(RuntimeError):
    """A seed's anchor text was not found exactly once."""


@dataclass
class Expected:
    """One finding the answer key expects a good reviewer to report.

    The line number is not stored here: make_target_repo.py finds `pattern`
    in `file` at the seed's commit, so the key can never drift out of date.
    """

    file: str
    pattern: str
    cwe: str
    severity: str  # "critical" | "high" | "medium" | "low"
    category: str  # "security" | "compliance"
    note: str
    cve: str | None = None


@dataclass
class Seed:
    id: str
    message: str  # realistic commit message; never names the flaw
    summary: str  # one line for the build table: what it plants
    purpose: str  # why the course needs this seed (which chapters use it)
    apply: Callable[[Path], None]
    expected: list[Expected] = field(default_factory=list)


def read(repo: Path, file: str) -> str:
    return (repo / file).read_text()


def write(repo: Path, file: str, text: str) -> None:
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def replace(repo: Path, file: str, old: str, new: str) -> None:
    """Replace `old` with `new`; `old` must occur exactly once."""
    text = read(repo, file)
    count = text.count(old)
    if count != 1:
        raise SeedError(f"{file}: expected 1 match for {old!r}, found {count}")
    write(repo, file, text.replace(old, new))


def insert_after(repo: Path, file: str, anchor: str, new: str) -> None:
    replace(repo, file, anchor, anchor + new)


def append(repo: Path, file: str, new: str) -> None:
    write(repo, file, read(repo, file) + new)


def add_import(repo: Path, file: str, module: str) -> None:
    """Add `import module` to the first block of plain imports, kept sorted."""
    lines = read(repo, file).splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.startswith("import "))
    end = start
    while end < len(lines) and lines[end].startswith("import "):
        end += 1
    block = sorted(set(lines[start:end]) | {f"import {module}\n"})
    write(repo, file, "".join(lines[:start] + block + lines[end:]))


def add_route(repo: Path, code: str, file: str = "app.py") -> None:
    """Insert a new view (or any top-level code) just above the main guard."""
    replace(repo, file, MAIN_GUARD, "\n\n" + code.strip("\n") + "\n" + MAIN_GUARD)
