"""Read, write, edit, search, and run a command inside one directory.

Call the methods directly. Tool descriptions and an invoker are not part of
this module.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_READ_LINES = 400
MAX_MATCHES = 100
MAX_OUTPUT_CHARS = 8000
COMMAND_TIMEOUT = 20
SKIP_DIRS = {".git", "__pycache__", ".venv", ".pytest_cache"}


class ToolError(Exception):
    """A tool refused the call or the operation failed."""


@dataclass(frozen=True)
class TextMatch:
    path: str
    line_number: int
    line: str


@dataclass(frozen=True)
class EditResult:
    path: str
    line_numbers: tuple[int, ...]


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class Toolset:
    """Tools bound to `root`. Every path stays inside that directory."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ToolError(f"Tool root is not a directory: {self.root}")

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        """Return the file text. Line 1 is the first line. At most MAX_READ_LINES lines."""
        file = self._file(path)
        lines = file.read_text(encoding="utf-8").splitlines()
        start, end = _span(start_line, end_line, len(lines))
        if end - start + 1 > MAX_READ_LINES:
            raise ToolError(
                f"Refusing to read {end - start + 1} lines of {path}. "
                f"Ask for at most {MAX_READ_LINES} lines."
            )
        return "\n".join(lines[start - 1:end])

    def write_file(self, path: str, content: str) -> str:
        """Create or replace a file. Returns the path relative to the root."""
        if not isinstance(content, str):
            raise ToolError("content must be text")
        file = self._inside(path)
        if file.exists() and not file.is_file():
            raise ToolError(f"Not a file: {path}")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8", newline="\n")
        return _relative(self.root, file)

    def edit_file(self, path: str, old: str, new: str) -> EditResult:
        """Replace the one occurrence of `old` with `new`. Returns the new line numbers."""
        if not isinstance(old, str) or not old:
            raise ToolError("old text must not be empty")
        if not isinstance(new, str):
            raise ToolError("new text must be text")
        file = self._file(path)
        content = file.read_text(encoding="utf-8")
        found = content.count(old)
        if found == 0:
            raise ToolError(f"Text not found in {path}")
        if found > 1:
            raise ToolError(f"Text appears {found} times in {path}; edit needs one match")
        start = content[:content.index(old)].count("\n") + 1
        updated = content.replace(old, new, 1)
        file.write_text(updated, encoding="utf-8", newline="\n")
        count = len(new.splitlines()) if new else 0
        return EditResult(_relative(self.root, file), tuple(range(start, start + count)))

    def search(self, text: str, path: str = ".") -> list[TextMatch]:
        """Find an exact piece of text. Each hit is a path, a line number, and that line."""
        if not isinstance(text, str) or not text:
            raise ToolError("search text must not be empty")
        start = self._inside(path)
        if not start.exists():
            raise ToolError(f"Path not found: {path}")
        files = [start] if start.is_file() else _files(start)
        matches: list[TextMatch] = []
        for file in files:
            if not file.resolve().is_relative_to(self.root):
                continue
            try:
                lines = file.read_text(encoding="utf-8").splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            rel = _relative(self.root, file)
            for number, line in enumerate(lines, 1):
                if text not in line:
                    continue
                matches.append(TextMatch(rel, number, line))
                if len(matches) >= MAX_MATCHES:
                    return matches
        return matches

    def run_command(self, args: list[str], timeout: float = COMMAND_TIMEOUT) -> CommandResult:
        """Run a program with arguments. No shell, so metacharacters stay ordinary text."""
        if (
            not isinstance(args, list)
            or not args
            or any(not isinstance(arg, str) or not arg for arg in args)
        ):
            raise ToolError("args must be a non-empty list of non-empty strings")
        if args[0].startswith("-"):
            raise ToolError(f"Command must be a program name, not an option: {args[0]!r}")
        try:
            completed = subprocess.run(
                args,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"Command timed out after {timeout}s") from exc
        except OSError as exc:
            raise ToolError(f"Command failed to start: {exc}") from exc
        return CommandResult(
            tuple(args),
            completed.returncode,
            _cap(completed.stdout),
            _cap(completed.stderr),
        )

    def _file(self, path: str) -> Path:
        file = self._inside(path)
        if not file.is_file():
            raise ToolError(f"File not found: {path}")
        return file

    def _inside(self, path: str) -> Path:
        if not isinstance(path, str) or not path or Path(path).is_absolute() or "\x00" in path:
            raise ToolError(f"Only relative paths inside the root are allowed: {path!r}")
        full = (self.root / path).resolve()
        if not full.is_relative_to(self.root):
            raise ToolError(f"Path escapes the root: {path!r}")
        return full


def _span(start_line: int, end_line: int | None, total: int) -> tuple[int, int]:
    if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
        raise ToolError("start_line must be a line number >= 1")
    end = total if end_line is None else end_line
    if isinstance(end, bool) or not isinstance(end, int) or end < start_line:
        raise ToolError("Need start_line <= end_line")
    if total == 0 or start_line > total:
        raise ToolError(f"File has {total} lines")
    return start_line, min(end, total)


def _files(directory: Path) -> list[Path]:
    found: list[Path] = []
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(directory).parts):
            continue
        found.append(path)
    return found


def _relative(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root).as_posix()


def _cap(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    cut = len(text) - MAX_OUTPUT_CHARS
    return text[:MAX_OUTPUT_CHARS] + f"\n[truncated: {cut} characters cut]"
