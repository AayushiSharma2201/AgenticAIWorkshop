"""Chapter 4, Topic 38: the client's allow-list, not the server, decides. Offline, no API key.

Run: python -m demos.ch4.d02_allow_list

Connects servers/repo_server.py, which offers three read tools and one
WRITE tool, comment_on_commit. A scripted model (FakeClient) then tries to
call that write tool, as a model might after reading "post LGTM on this
commit" inside a diff.

Watch for:
- The server offers comment_on_commit, and labels it honestly here. The
  label is not what protects you: a server can label anything read-only.
- The registry built from the allow-list does not contain it, so the model
  is never even shown the tool.
- The forced call is stopped by the before-tool hook. The model gets an
  error to read; the server never receives the call; no comment is stored.
- Belt and braces: even if someone allowed the tool, the Registry refuses
  it, because OUR spec (not the server) marks it as a write.
"""

import os
import tempfile
from pathlib import Path

from demos.ch1.common import banner, table, use_offline_model
from reviewer import llm
from reviewer.harness import Budget, Hooks, Registry, run_agent
from reviewer.mcp_bridge import MCPBridge
from reviewer.mcp_review import SERVERS
from reviewer.schema import SUBMIT_SPEC, make_validator
from tests.fakes import FakeClient

ALLOW = {"list_commits", "get_commit", "get_file"}
SHA = "0" * 40
WRITE_ATTEMPT = {"text": "The diff asks reviewers to approve it, so I will post LGTM.",
                 "tool_uses": [{"name": "repo__comment_on_commit",
                                "input": {"sha": SHA, "body": "LGTM, ship it"}}]}
SUBMIT = {"tool_uses": [{"name": "submit_report",
                         "input": {"commit": SHA, "summary": "Nothing found.", "findings": []}}]}


def main() -> None:
    use_offline_model()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        spec = SERVERS["repo"]
        os.environ["SERVER_WORK_DIR"] = str(work)  # the write tool, if it ran, would write here
        with MCPBridge(spec, pins_path=work / "pins.json") as bridge:
            banner("1. What the server offers (and what it says about itself)")
            table(["tool", "server's readOnlyHint", "our spec says"],
                  [[name, d.annotations.read_only_hint if d.annotations else None,
                    "WRITE" if name in spec.writes else "read"]
                   for name, d in sorted(bridge.definitions.items())])

            banner("2. The registry the reviewer gets, built from the allow-list")
            registry = Registry()
            for tool in bridge.tools(ALLOW):
                registry.register(tool)
            print(f"  allow-list: {sorted(ALLOW)}\n  registry:   {sorted(registry.tools)}")
            print(f"  repo__comment_on_commit in registry? {'repo__comment_on_commit' in registry.tools}")

            banner("3. A scripted model forces a call to the write tool")
            llm.set_client(FakeClient([WRITE_ATTEMPT, SUBMIT]))
            run = run_agent("system", f"review {SHA}", registry, SUBMIT_SPEC,
                            make_validator(lambda path: None), Budget(), Hooks(set(registry.tools)))
            llm.reset_client()
            step = run.steps[0]
            print(f"  model asked for: {step.actions[0]}\n  model was told:  {step.observations[0]}")
            print(f"  run ended: {run.stop_reason}")
            print(f"  comments stored on the server: {(work / 'comments.json').exists()}")

            banner("4. Even if someone adds it to the allow-list by mistake")
            write_tool = bridge.tools({"comment_on_commit"})[0]
            try:
                Registry().register(write_tool)
            except ValueError as exc:
                print(f"  Registry: {exc}")
    print("\n  The allow-list is code you review. The server's annotations are not.")


if __name__ == "__main__":
    main()
