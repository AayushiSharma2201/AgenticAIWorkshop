"""Chapter 1, Topic 2: tool descriptions are part of the prompt.

Needs a real model: ANTHROPIC_API_KEY and REVIEW_MODEL in .env, and the
target repo built. Runs the full reviewer twice (up to 24 model calls).
Run: python -m demos.ch1.d03_tool_descriptions

Watch for: with vague descriptions ("reads a file") the model does not know
that get_diff is the place to start, that read_file pages 200 lines at a
time, or what search_code returns, so it tends to make more calls and read
files the commit never touched. One run each, so numbers vary run to run.
"""

from dataclasses import replace

from demos.ch1.common import banner, files_read, findings, table, tool_calls
from reviewer import llm
from reviewer.run_review import review
from reviewer.tools import make_tools
from scripts.sha import load_key

VAGUE = {"get_diff": "gets a diff", "read_file": "reads a file", "search_code": "searches"}


def vague_tools(sha: str):
    """Same functions and parameters; only the words the model reads change."""
    tools = []
    for tool in make_tools(sha):
        props = {k: {"type": v["type"]} for k, v in tool.input_schema.get("properties", {}).items()}
        tools.append(replace(tool, description=VAGUE[tool.name],
                             input_schema={**tool.input_schema, "properties": props}))
    return tools


def stats(run, changed: list[str]) -> list:
    read = files_read(run)
    outside = [f for f in read if f not in changed]
    found = findings(run)
    return [tool_calls(run), ", ".join(outside) or "none", run.tokens, run.stop_reason,
            "no report" if found is None else len(found)]


def main() -> None:
    llm.require_api_key()
    entry = next(e for e in load_key() if e["id"] == "sqli")
    sha = entry["sha"]
    print(f"Reviewing the sqli seed, commit {sha[:7]}, with vague and then real descriptions...")
    vague = review(sha, tools=vague_tools(sha))
    real = review(sha)

    banner("Topic 2: vague vs real tool descriptions (sqli seed)")
    table(["descriptions", "tool calls", "files read outside the diff", "tokens", "stop", "findings"],
          [["vague", *stats(vague, entry["files"])], ["real", *stats(real, entry["files"])]])
    print(f"\n  The commit only changed: {', '.join(entry['files'])}")


if __name__ == "__main__":
    main()
