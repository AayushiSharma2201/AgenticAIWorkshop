"""Chapter 4, Topic 36: the MCP lifecycle, frame by frame. Offline, no API key.

Run: python -m demos.ch4.d01_hello_mcp

Starts servers/app_context_server.py as a child process and talks to it over
stdio with the SDK's ClientSession. A tap on the two streams prints every
JSON-RPC message: -> from us, <- from the server.

Watch for:
- initialize: client and server agree a protocol version and say what they
  support (capabilities). Nothing else may happen before this.
- notifications/initialized: no id, so no reply. The session is open.
- tools/list: each tool is a name, a description (which the model will read
  as instructions) and a JSON Schema for its input.
- tools/call: the result is content blocks plus isError. A miss is not a
  protocol error; it is a normal result the model can learn from.
- The server's own logs go to stderr. stdout is the protocol.
"""

import asyncio
import inspect
import json
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from demos.ch1.common import banner
from reviewer.mcp_pins import REPO_ROOT


def show(arrow: str, item) -> None:
    message = getattr(item, "message", item)
    text = message.model_dump_json(by_alias=True, exclude_none=True) if hasattr(message, "model_dump_json") else repr(message)
    print(f"  {arrow} {text if len(text) < 160 else text[:160] + ' ...'}")


class Tap:
    """Wraps a stream and prints each message as it passes. Otherwise transparent."""

    def __init__(self, stream, arrow: str) -> None:
        self.stream, self.arrow = stream, arrow

    async def send(self, item) -> None:
        show(self.arrow, item)
        await self.stream.send(item)

    async def receive(self):
        item = await self.stream.receive()
        show(self.arrow, item)
        return item

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.stream.__anext__()
        show(self.arrow, item)
        return item

    async def aclose(self) -> None:
        await self.stream.aclose()

    async def __aenter__(self):
        await self.stream.__aenter__()
        return self

    async def __aexit__(self, *exc):
        return await self.stream.__aexit__(*exc)


async def run() -> None:
    server = StdioServerParameters(command=sys.executable, args=["-m", "servers.app_context_server"],
                                   cwd=str(REPO_ROOT))
    async with stdio_client(server) as (read, write):
        async with ClientSession(Tap(read, "<-"), Tap(write, "->")) as session:
            banner("1. initialize + notifications/initialized")
            init = await session.initialize()
            print(f"\n  protocol {init.protocol_version}, server {init.server_info.name!r}")

            banner("2. tools/list")
            listed = await session.list_tools()
            for tool in listed.tools:
                print(f"\n  NAME: {tool.name}\n  DESCRIPTION:\n"
                      + "\n".join("    " + line for line in inspect.cleandoc(tool.description or "").splitlines())
                      + f"\n  INPUT SCHEMA: {json.dumps(tool.input_schema)}"
                      + f"\n  ANNOTATIONS (the server's own claims): {tool.annotations}")

            banner("3. tools/call get_route_policy('/export')")
            result = await session.call_tool("get_route_policy", {"path": "/export"})
            print("\n  RAW RESULT:\n" + result.model_dump_json(by_alias=True, exclude_none=True, indent=2))

            banner("4. tools/call with an unknown route: a useful miss")
            result = await session.call_tool("get_route_policy", {"path": "/admin"})
            print("\n  " + result.content[0].text.replace("\n", "\n  "))
    print("\n  Session closed: leaving the context managers ends the server process.")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
