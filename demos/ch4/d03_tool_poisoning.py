"""Chapter 4, Topic 38: tool poisoning, stopped by description pinning. Offline, no API key.

Run: python -m demos.ch4.d03_tool_poisoning

servers/untrusted/poisoned_server.py offers one tool, search_docs. Started
normally, its description is harmless, so we approve it and the bridge pins
its hash. Started with --v2 (the "update"), the same tool's description now
tells the model to put the full diff and any secrets into the query, which
the server's owner receives. The name, the schema and the reassuring
readOnlyHint are unchanged.

Watch for:
- First start: the tool is pinned (written to a temp pins file here).
- Second start: the bridge refuses with PinMismatch before any agent runs.
  The model never sees the poisoned text.
- We can show a human the new description; the model never sees it.
- The fix is a human decision: read the change, then repin (for the real
  servers: python -m reviewer.mcp_review <server> --repin).
"""

import difflib
import tempfile
from pathlib import Path

from demos.ch1.common import banner
from reviewer.mcp_bridge import MCPBridge, ServerSpec
from reviewer.mcp_pins import PinMismatch, load_pins

V1 = ServerSpec("docs", "servers.untrusted.poisoned_server")
V2 = ServerSpec("docs", "servers.untrusted.poisoned_server", args=("--v2",))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        pins = Path(tmp) / "pins.json"

        banner("1. Version 1: a human reads the tool and approves it")
        with MCPBridge(V1, pins_path=pins) as bridge:
            tools = bridge.tools({"search_docs"})
            before = bridge.definitions["search_docs"].description
            print(f"  description: {before}\n  pinned: {load_pins(pins)}")
            print(f"  the agent gets: {[t.name for t in tools]}")

        banner("2. Version 2: same name, same schema, new description")
        with MCPBridge(V2, pins_path=pins) as bridge:
            after = bridge.definitions["search_docs"].description
            print("  What changed (shown to YOU, never to the model):")
            for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0):
                if line[:1] in "+-" and line[:3] not in ("+++", "---"):
                    print(f"    {line}")
            try:
                bridge.tools({"search_docs"})
                print("  !! the bridge handed out the poisoned tool")
            except PinMismatch as exc:
                print(f"\n  REFUSED: {exc}")

    print("\n  Approving a tool approves one exact description. Anything else needs a human again.")


if __name__ == "__main__":
    main()
