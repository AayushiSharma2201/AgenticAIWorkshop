"""Chapter 1, Topic 1: a fixed workflow vs an agent, on the traversal seed.

Needs a real model: ANTHROPIC_API_KEY and REVIEW_MODEL in .env, and the
target repo built (python scripts/make_target_repo.py). Makes about 5-12
model calls.
Run: python -m demos.ch1.d01_workflow_vs_agent

Watch for: the workflow gets one call and only the diff. The diff shows
os.path.join(config.REPORTS_DIR, name) but not what REPORTS_DIR is, nor that
/download next door checks the name and requires login. The agent can follow
the code to those places, at the price of more calls and tokens.
"""

from demos.ch1.common import banner, describe, files_read, findings, table, tool_calls
from reviewer import llm
from reviewer.harness import MAX_OUTPUT_TOKENS
from reviewer.prompts import REVIEWER_SYSTEM
from reviewer.run_review import review
from reviewer.schema import SUBMIT_SPEC
from reviewer.tools import make_tools
from scripts.sha import load_key, sha_for


def workflow(sha: str) -> dict:
    """(a) One fixed step: diff in, findings out. No tools to look further."""
    diff = next(t for t in make_tools(sha) if t.name == "get_diff").fn()
    response = llm.get_client().messages.create(
        model=llm.model("review"), max_tokens=MAX_OUTPUT_TOKENS, system=REVIEWER_SYSTEM,
        tools=[SUBMIT_SPEC], messages=[{"role": "user", "content": (
            f"Review commit {sha}. This diff is all you get; you cannot read other files. "
            f"Report by calling submit_report.\n\n{diff}")}])
    calls = [b for b in response.content if b.type == "tool_use"]
    return {"files": [], "calls": 1, "tool calls": 0,
            "tokens": response.usage.input_tokens + response.usage.output_tokens,
            "findings": calls[0].input.get("findings", []) if calls else None}


def agent(sha: str) -> dict:
    """(b) The Chapter 1 agent: it decides what to read next."""
    run = review(sha)
    return {"files": files_read(run), "calls": len(run.steps), "tool calls": tool_calls(run),
            "tokens": run.tokens, "findings": findings(run), "stop": run.stop_reason}


def count(found: list | None):
    return "no report" if found is None else len(found)


def main() -> None:
    llm.require_api_key()
    sha = sha_for("traversal", load_key())
    print(f"Reviewing the traversal seed, commit {sha[:7]}, two ways...")
    a, b = workflow(sha), agent(sha)

    banner("Topic 1: workflow vs agent (traversal seed)")
    table(["", "(a) workflow", "(b) agent"], [
        ["files read", ", ".join(a["files"]) or "none (diff only)", ", ".join(b["files"]) or "none"],
        ["model calls", a["calls"], b["calls"]],
        ["tool calls", a["tool calls"], b["tool calls"]],
        ["tokens", a["tokens"], b["tokens"]],
        ["findings", count(a["findings"]), count(b["findings"])],
    ])
    for name, result in (("(a) workflow", a), ("(b) agent", b)):
        print(f"\n  {name} findings:")
        for line in describe(result["findings"]):
            print(f"    {line}")
    print("\n  A fixed workflow is the right choice when the diff alone holds everything the check"
          "\n  needs (a secret-pattern scan, a dependency pin check): it is cheaper, faster and the"
          "\n  same every time.")


if __name__ == "__main__":
    main()
