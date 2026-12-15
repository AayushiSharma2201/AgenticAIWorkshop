"""toolset.py: read, write, edit, search, and run_command stay inside the root."""

import sys

import pytest

from toolset import ToolError, Toolset


@pytest.fixture
def tools(tmp_path):
    (tmp_path / "app.py").write_text(
        "def lookup(user_id):\n"
        "    query = f\"SELECT {user_id}\"\n"
        "    return query\n",
        encoding="utf-8",
    )
    return Toolset(tmp_path)


def test_read_file_returns_the_asked_lines(tools):
    assert tools.read_file("app.py", 2, 2) == '    query = f"SELECT {user_id}"'


def test_write_and_edit(tools):
    tools.write_file("notes/a.txt", "alpha\nbeta\n")
    edited = tools.edit_file("notes/a.txt", "beta", "gamma")
    assert edited.line_numbers == (2,)
    assert tools.read_file("notes/a.txt") == "alpha\ngamma"


def test_edit_rejects_a_missing_or_repeated_match(tools):
    with pytest.raises(ToolError, match="not found"):
        tools.edit_file("app.py", "missing", "x")
    with pytest.raises(ToolError, match="2 times"):
        tools.edit_file("app.py", "query", "cursor")


def test_search_finds_the_line(tools):
    hits = tools.search("SELECT", "app.py")
    assert [(hit.path, hit.line_number) for hit in hits] == [("app.py", 2)]


def test_paths_outside_the_root_are_refused(tools, tmp_path):
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("nope", encoding="utf-8")
    for path in ("../secret.txt", str(outside), "nested/../../secret.txt"):
        with pytest.raises(ToolError):
            tools.read_file(path)
        with pytest.raises(ToolError):
            tools.write_file(path, "x")


def test_run_command_does_not_use_a_shell(tools):
    result = tools.run_command([sys.executable, "-c", "import sys; print(sys.argv[1])", "a && b"])
    assert result.returncode == 0
    assert result.stdout.strip() == "a && b"


def test_run_command_times_out(tools):
    with pytest.raises(ToolError, match="timed out"):
        tools.run_command([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)
